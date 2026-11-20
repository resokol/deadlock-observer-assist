import {
  BroadcastAgent, BroadcastGateway, DemoSource, InterceptorStage, Logger,
  MessagePacketType, Parser, ParserConfiguration, Protocol,
} from '@deademx/deadlock';

const url = new URL(process.argv[2]);
const match = /^\/tv\/(\d+)_(\d+)$/.exec(url.pathname);
if (!match || !/^[a-z0-9-]+\.steamcontent\.com$/.test(url.hostname) ||
    !['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.port || url.search || url.hash) {
  throw new Error('Expected an official Valve SourceTV URL');
}

const gateway = new BroadcastGateway(`${url.hostname}/tv`, url.protocol === 'https:' ? Protocol.HTTPS : Protocol.HTTP);
const agent = new BroadcastAgent(gateway, `${match[1]}_${match[2]}`, Logger.NOOP);
const parser = new Parser(new ParserConfiguration({
  messagePacketTypes: [MessagePacketType.SVC_PACKET_ENTITIES],
  entityClasses: ['CCitadelPlayerController'],
}), Logger.NOOP);

let lastOutput = 0;
parser.registerPostInterceptor(InterceptorStage.DEMO_PACKET, () => {
  const now = Date.now();
  if (now - lastOutput < 320) return;
  lastOutput = now;
  const players = [];
  for (const controller of parser.getDemo().getEntitiesByClassName('CCitadelPlayerController')) {
    if (![2, 3].includes(controller.getField('m_iTeamNum'))) continue;
    const stat = key => controller.getField(`m_PlayerDataGlobal.${key}`);
    const name = controller.getField('m_iszPlayerName');
    const values = [stat('m_iPlayerKills'), stat('m_iDeaths'), stat('m_iPlayerAssists')];
    if (!(stat('m_nHeroID') > 0) || typeof name !== 'string' || !name.trim() ||
        !values.every(value => Number.isInteger(value) && value >= 0)) continue;
    players.push([name.slice(0, 160), ...values]);
  }
  if ([8, 12].includes(players.length)) {
    process.stdout.write(`${JSON.stringify({match_id: match[1], players})}\n`);
  }
});

try {
  await parser.parse(agent.stream(), DemoSource.HTTP_BROADCAST);
} finally {
  await parser.dispose();
}
