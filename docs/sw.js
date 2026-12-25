/* Keeps the app shell available and always tries the network first, so data is never stale. */
var C='mnq-v6',SHELL=['./','style.css','quotes.js','chart-utils.js','research-utils.js','trade-utils.js','surfaces-utils.js','livebar.js','nowbar.js','bias.html','surfaces.html','calendar.html','companies.html','research.html'];
self.addEventListener('install',function(e){e.waitUntil(caches.open(C).then(function(c){return c.addAll(SHELL)}).catch(function(){}));self.skipWaiting()});
self.addEventListener('activate',function(e){e.waitUntil(caches.keys().then(function(k){return Promise.all(k.filter(function(x){return x!==C}).map(function(x){return caches.delete(x)}))}));self.clients.claim()});
self.addEventListener('fetch',function(e){
  var u=new URL(e.request.url);if(e.request.method!=='GET'||u.origin!==location.origin)return;
  e.respondWith(fetch(e.request).then(function(r){var cp=r.clone();caches.open(C).then(function(c){c.put(e.request,cp)});return r}).catch(function(){return caches.match(e.request)}));
});
