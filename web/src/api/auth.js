import client from './client'

/** POST /auth/demo/login -> {token, user}（演示专用通道，白名单内的演示账号免凭证）
 *  username 省略或为空时不带请求体，由服务端落到默认演示账号（兼容旧行为） */
export function demoLogin(username) {
  return client.post('/auth/demo/login', username ? { username } : undefined).then((r) => r.data)
}

/** GET /auth/demo/accounts -> {default, accounts: [{username, display_name, post, role}]}
 *  （免登录；登录页「演示身份」胶囊的数据源，只含白名单内已预置且未禁用的账号） */
export function getDemoAccounts() {
  return client.get('/auth/demo/accounts').then((r) => r.data)
}

/** GET /auth/dingtalk/config -> {enabled, client_id}（前端据此显隐钉钉登录入口） */
export function getDingtalkConfig() {
  return client.get('/auth/dingtalk/config').then((r) => r.data)
}

/** POST /auth/dingtalk/login -> {token, user}（authCode 换工号登录/自动建号） */
export function dingtalkLogin(authCode) {
  return client.post('/auth/dingtalk/login', { auth_code: authCode }).then((r) => r.data)
}
