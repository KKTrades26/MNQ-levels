/* Live MNQ price bar. Reads the price from the Cloudflare helper every 10 seconds. */
(function(){
  var API='https://empty-hill-c668mnq-helper.keyaank28.workers.dev';
  var nav=document.querySelector('.nav');if(!nav)return;
  var bar=document.createElement('div');
  bar.style.cssText='display:flex;flex-wrap:wrap;align-items:center;gap:14px;background:#12161f;border:1px solid #1e2533;border-radius:14px;padding:12px 16px;margin:14px 0 0;font-variant-numeric:tabular-nums';
  bar.innerHTML='<span style="font-size:12px;font-weight:600;letter-spacing:.06em;color:#8b93a7">MNQ LIVE</span><span id="lbp" style="font-size:24px;font-weight:700">…</span><span id="lbc" style="font-size:15px;font-weight:600"></span><span id="lbn" style="font-size:13px;color:#aab2c5;flex:1 1 260px"></span><span id="lbt" style="font-size:12px;color:#8b93a7"></span>';
  nav.parentNode.insertBefore(bar,nav.nextSibling);
  var $=function(i){return document.getElementById(i)},lv=null,fx=function(n){return Number(n).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2})};
  fetch('data/levels.json?t='+Date.now()).then(function(r){return r.json()}).then(function(d){lv=d;tick()}).catch(function(){});
  function tick(){
    if(document.hidden)return;
    fetch(API+'/quote?s=MNQ%3DF&t='+Date.now()).then(function(r){return r.json()}).then(function(j){
      var q=j['MNQ=F'];if(!q||q.price==null)throw 0;
      var ch=q.price-q.prev;
      $('lbp').textContent=fx(q.price);
      $('lbc').textContent=(ch>=0?'+':'')+fx(ch)+' ('+(ch>=0?'+':'')+(ch/q.prev*100).toFixed(2)+'%)';
      $('lbc').style.color=ch>=0?'#00c853':'#b266ff';
      if(lv&&lv.levels){
        var up=null,dn=null;
        lv.levels.forEach(function(l){var d=l.mnq-q.price;if(d>=0&&(!up||d<up.d))up={n:l.name,d:d};if(d<0&&(!dn||-d<dn.d))dn={n:l.name,d:-d}});
        $('lbn').innerHTML=(up?'Next above: <b style="color:#e6e9ef">'+up.n+'</b> '+Math.round(up.d)+' pts':'')+(up&&dn?' &nbsp;&middot;&nbsp; ':'')+(dn?'Next below: <b style="color:#e6e9ef">'+dn.n+'</b> '+Math.round(dn.d)+' pts':'')}
      $('lbt').textContent='updated '+new Date().toLocaleTimeString('en-US',{hour:'numeric',minute:'2-digit',second:'2-digit'});
    }).catch(function(){$('lbt').textContent='live price unavailable'});
  }
  tick();setInterval(tick,10000);document.addEventListener('visibilitychange',tick);
})();
