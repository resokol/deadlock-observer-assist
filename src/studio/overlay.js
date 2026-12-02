'use strict';
(async () => {
  const game = new URLSearchParams(location.search).get('game');
  if (!Object.hasOwn(Hud.games,game)) return;
  const board = document.querySelector('#board');
  let design = Hud.defaults(game), state = null, version = 0, branding = null, brandRevision = 0;
  const draw = () => Hud.render(board,game,state,design,{branding});
  const events = new EventSource('/'+game+'/events');
  events.addEventListener('branding',({data})=>{
    brandRevision++; branding={...JSON.parse(data),baseURL:location.origin}; draw();
  });
  events.onopen=async()=>{
    const version=brandRevision;
    try {
      const response=await fetch('/branding/'+game,{cache:'no-store'});
      const data=await response.json();
      if(response.ok && brandRevision===version) {branding={...data,baseURL:location.origin};draw();}
    } catch { /* EventSource reconnects when the receiver returns. */ }
  };
  events.onmessage = ({data}) => {state=JSON.parse(data); draw();};
  events.addEventListener('layout',({data}) => {version++; design=Hud.layout(game,JSON.parse(data)); draw();});
  const response = await fetch('/'+game+'/layout',{cache:'no-store'});
  if(response.ok) {
    const stored = await response.json();
    if(!version) {design=Hud.layout(game,stored); draw();}
  }
})();
