/* Revision 2.1: canonical web auth and supported read-only connection contracts.
 * Never accept a fixture session or a broker credential in URL/storage.
 * The unpublished candidate must not initiate live auth/onboarding from a preview.
 */
(function(global){
  'use strict';
  const origin='https://www.talitrade.com';
  const routes=Object.freeze({'/app':'home','/app/':'home','/app/accounts':'accounts','/app/accounts/':'accounts','/app/connections':'accounts','/app/connections/':'accounts','/founder-beta':'home','/founder-beta/':'home'});
  function initialPage(path){return Object.hasOwn(routes,path)?routes[path]:null;}
  function canonical(location){return location?.origin===origin&&initialPage(location.pathname)!==null;}
  function authConfig(c,location){
    if(!canonical(location)||c?.canonicalLoginDomain!=='www.talitrade.com'||c.loginDomain!==c.canonicalLoginDomain)throw Error('Sign-in host is not approved');
    if(c.authMode==='oidc'&&c.oidcEnabled===true){
      const u=new URL(c.oidcAuthorizeUrl);
      if(u.origin!=='https://oauth.telegram.org'||u.username||u.password||u.hash||!/^\d+$/.test(String(c.oidcClientId)))throw Error('Invalid Telegram configuration');
      return {mode:'oidc',url:u.href,clientId:String(c.oidcClientId)};
    }
    if(c.authMode==='legacy_widget'&&c.hasBotToken===true&&c.botUsername===c.canonicalBotUsername&&/^[A-Za-z0-9_]{5,64}$/.test(c.botUsername))return {mode:'widget',bot:c.botUsername};
    throw Error('Telegram sign-in unavailable');
  }
  function oidcUrl(config,state,nonce){
    if(config.mode!=='oidc'||!state||!nonce)throw Error('Sign-in unavailable');
    const u=new URL(config.url);
    if(u.origin!=='https://oauth.telegram.org')throw Error('Invalid authorization origin');
    u.search=new URLSearchParams({client_id:config.clientId,response_type:'id_token',scope:'openid profile',redirect_uri:origin+'/app',state,nonce,response_mode:'fragment'}).toString();
    return u.href;
  }
  function callback(hash,expectedState,nonce){
    const p=new URLSearchParams(hash.replace(/^#/,''));
    if(!p.has('id_token')&&!p.has('error'))return null;
    if(p.has('error')||!expectedState||!nonce||p.getAll('state').length!==1||p.get('state')!==expectedState||p.getAll('id_token').length!==1||!p.get('id_token'))throw Error('Telegram sign-in did not complete');
    return {id_token:p.get('id_token'),nonce,redirect_uri:origin+'/app'};
  }
  function widgetPayload(v){
    if(!Number.isSafeInteger(v?.id)||v.id<=0||!Number.isSafeInteger(v.auth_date)||typeof v.hash!=='string'||!/^[a-f0-9]{64}$/i.test(v.hash))throw Error('Invalid Telegram sign-in response');
    const out={id:v.id,auth_date:v.auth_date,hash:v.hash};
    for(const k of ['first_name','last_name','username','photo_url'])if(typeof v[k]==='string')out[k]=v[k];
    return out;
  }
  function sessionToken(v){if(v?.ok!==true||typeof v.access_token!=='string'||!v.access_token.trim())throw Error('Sign-in not confirmed');return v.access_token;}
  function canConnect(service){return service?.accepting_connections===true;}
  function connectionPayload(input){const token=String(input??'').trim();if(token.length<20||token.length>4096||/\s/.test(token))throw Error('Enter a valid read-only API token');return {token};}
  function connectionResult(v){
    const c=v?.card;
    if(v?.ok!==true||!Number.isSafeInteger(c?.id)||c.id<=0||c.account_key!=='mtapi:'+c.id)throw Error('Connection outcome unconfirmed');
    return {id:c.account_key,active:c.status==='active'};
  }
  global.TaliRevisionEntry=Object.freeze({canonical,initialPage,authConfig,oidcUrl,callback,widgetPayload,sessionToken,canConnect,connectionPayload,connectionResult});
})(globalThis);
