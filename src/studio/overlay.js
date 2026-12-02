'use strict';
(async () => {
  const game = new URLSearchParams(location.search).get('game');
  if (!Object.hasOwn(Hud.games,game)) return;
  const board = document.querySelector('#board');
  let design = Hud.defaults(game), state = null, version = 0;
  const draw = () => Hud.render(board,game,state,design);
  const events = new EventSource('/'+game+'/events');
  events.onmessage = ({data}) => {state=JSON.parse(data); draw();};
  events.addEventListener('layout',({data}) => {version++; design=Hud.layout(game,JSON.parse(data)); draw();});
  const response = await fetch('/'+game+'/layout',{cache:'no-store'});
  if(response.ok) {
    const stored = await response.json();
    if(!version) {design=Hud.layout(game,stored); draw();}
  }
})();
