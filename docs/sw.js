/* Network first, and skip the HTTP cache so a new page never mixes with a stale stylesheet. */
var C='mnq-v17',SHELL=['./','index.html','style.css?v=12','quotes.js','chart-utils.js','research-utils.js','portfolio-utils.js','portfolio-crypto.js','portfolio-config.js','portfolio.js','portfolio.css?v=2','trade-utils.js','surfaces-utils.js','livebar.js','nowbar.js','bias.html','surfaces.html','calendar.html','companies.html','research.html','portfolio.html'];
self.addEventListener('install',function(e){e.waitUntil(caches.open(C).then(function(c){return c.addAll(SHELL)}).catch(function(){}));self.skipWaiting()});
self.addEventListener('activate',function(e){e.waitUntil(caches.keys().then(function(k){return Promise.all(k.filter(function(x){return x!==C}).map(function(x){return caches.delete(x)}))}));self.clients.claim()});
self.addEventListener('fetch',function(e){
  var u=new URL(e.request.url);if(e.request.method!=='GET'||u.origin!==location.origin)return;
  var req=e.request;
  try{req=new Request(e.request,{cache:'no-cache'})}catch(err){}
  e.respondWith(fetch(req).then(function(r){var cp=r.clone();caches.open(C).then(function(c){c.put(e.request,cp)});return r}).catch(function(){return caches.match(e.request).then(function(hit){return hit||caches.match(e.request,{ignoreSearch:true})})}));
});
