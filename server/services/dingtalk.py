"""钉钉扫码登录服务端换证（新版 OAuth2 三步链路，见 auth.py 的 /auth/dingtalk/login）。

扫码回调带回一次性 authCode 后，由本模块完成：
  ① authCode + appKey/appSecret -> userAccessToken（api.dingtalk.com/v1.0/oauth2/userAccessToken）
  ② userAccessToken -> 用户信息（contact/users/me，取 unionId 与姓名）
  ③ 企业 access_token（oapi gettoken，进程内缓存规避频控）+ unionId -> userid（即工号）
userid 就是企业通讯录工号，上层用工号匹配 users.username。
"""
import threading
import time

import httpx

from server.config import settings

_TIMEOUT = 10.0  # 秒；钉钉接口正常响应在亚秒级

_corp_lock = threading.Lock()
_corp_cache: dict = {"token": "", "expire_at": 0.0}


class DingTalkError(Exception):
    """钉钉接口调用失败（网络异常 / 非 2xx / 业务错误码）。"""


class NotInOrgError(DingTalkError):
    """unionId 不在企业通讯录内（getbyunionid 查无 userid）。"""


def _request_json(
    method: str,
    url: str,
    *,
    headers: dict | None = None,
    params: dict | None = None,
    json: dict | None = None,
) -> dict:
    """同步请求并解析 JSON；网络异常 / 非 2xx / 非法响应体统一抛 DingTalkError。"""
    try:
        with httpx.Client(timeout=_TIMEOUT) as client:
            resp = client.request(method, url, headers=headers, params=params, json=json)
    except httpx.HTTPError as e:
        raise DingTalkError(f"网络请求失败: {e}") from e
    if resp.status_code != 200:
        # 错误体完整透传（钉钉 body 通常 <1KB，不截断——此前 [:200] 会把
        # requestid/code/message 截掉一半，排障时看不到真正的拒绝原因）
        raise DingTalkError(f"HTTP {resp.status_code}: {resp.text}")
    try:
        return resp.json()
    except ValueError as e:
        raise DingTalkError(f"响应不是合法 JSON: {resp.text}") from e


def exchange_user_access_token(code: str) -> str:
    """① 临时授权码换用户 access_token（新版 api，错误走 HTTP 状态码 + body）。"""
    body = _request_json(
        "POST",
        "https://api.dingtalk.com/v1.0/oauth2/userAccessToken",
        json={
            "clientId": settings.dingtalk_client_id,
            "clientSecret": settings.dingtalk_client_secret,
            "code": code,
            "grantType": "authorization_code",
        },
    )
    if not body.get("accessToken"):
        raise DingTalkError(f"换取 userAccessToken 失败: {body}")
    return body["accessToken"]


def get_user_profile(user_access_token: str) -> dict:
    """② 用户 token 取个人信息（unionId 必有；姓名视权限而定，允许缺失）。"""
    body = _request_json(
        "GET",
        "https://api.dingtalk.com/v1.0/contact/users/me",
        # 新版 api.dingtalk.com 用户级接口的 token 走专用头，不认 Authorization Bearer
        headers={"x-acs-dingtalk-access-token": user_access_token},
    )
    if not body.get("unionId"):
        raise DingTalkError(f"获取钉钉用户信息失败: {body}")
    return body


def get_corp_access_token() -> str:
    """③-a 企业 access_token；gettoken 有频控，按 expires_in 进程内缓存。"""
    with _corp_lock:
        now = time.time()
        if _corp_cache["token"] and now < _corp_cache["expire_at"]:
            return _corp_cache["token"]
        body = _request_json(
            "GET",
            "https://oapi.dingtalk.com/gettoken",
            params={
                "appkey": settings.dingtalk_client_id,
                "appsecret": settings.dingtalk_client_secret,
            },
        )
        if body.get("errcode") != 0 or not body.get("access_token"):
            raise DingTalkError(f"获取企业 token 失败: {body.get('errmsg') or body}")
        _corp_cache["token"] = body["access_token"]
        # 提前 5 分钟过期，避免边界上拿到即将失效的 token
        _corp_cache["expire_at"] = now + int(body.get("expires_in", 7200)) - 300
        return _corp_cache["token"]


def get_userid_by_unionid(unionid: str) -> str:
    """③-b 企业 token + unionId 换 userid（工号）。"""
    token = get_corp_access_token()
    body = _request_json(
        "POST",
        "https://oapi.dingtalk.com/topapi/user/getbyunionid",
        params={"access_token": token},
        json={"unionid": unionid},
    )
    # 60121 = 该 unionid 不存在；errcode 为 0 但 userid 为空同样视为不在通讯录
    if body.get("errcode") == 60121 or (
        body.get("errcode") == 0 and not (body.get("result") or {}).get("userid")
    ):
        raise NotInOrgError("该钉钉账号不在企业通讯录内")
    if body.get("errcode") != 0:
        raise DingTalkError(f"unionId 换 userid 失败: {body.get('errmsg') or body}")
    return body["result"]["userid"]


def resolve_userid(code: str) -> tuple[str, str | None]:
    """三步链路编排入口：authCode -> (userid=工号, 钉钉姓名或 None)。"""
    user_access_token = exchange_user_access_token(code)
    profile = get_user_profile(user_access_token)
    userid = get_userid_by_unionid(profile["unionId"])
    return userid, profile.get("nick") or profile.get("name")
