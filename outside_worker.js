// The outside check (docs/outside-check.md): a small program in the owner's own Cloudflare account, started by Cloudflare every minute.
// The Monitor writes "I am here" into one row of a small D1 database. When that has stopped, this asks the servers' sites whether they
// still answer, and sends an alert over the owner's channels. outside_check.py puts it there; nothing on the internet can call it.
//   env.DB        the D1 database            env.CHANNELS   the alert channels of the Monitor, as JSON (a secret)
const NOW = "((julianday('now') - 2440587.5) * 86400.0)";
const LEVEL = { down: ['high', 'rotating_light'], recovered: ['default', 'white_check_mark'], info: ['default', 'information_source'] };
const list = names => names.length < 2 ? names.join('') : names.slice(0, -1).join(', ') + ' and ' + names.at(-1);
const minutes = seconds => {
  const n = Math.max(1, Math.round(seconds / 60));
  return n < 120 ? `${n} minute${n === 1 ? '' : 's'}` : n < 2880 ? `${Math.round(n / 60)} hours` : `${Math.round(n / 1440)} days`;
};

async function deliver(channels, title, message, level) {
  const [priority, tag] = LEVEL[level], ascii = text => text.replace(/[^\x20-\x7e]+/g, '?').slice(0, 120), sends = [];
  const post = (name, url, headers, body) => sends.push((async () => {
    try {
      const answer = await fetch(url, { method: 'POST', headers: { 'User-Agent': 'ATS-Monitor/1', ...headers }, body, redirect: 'manual', signal: AbortSignal.timeout(15000) });
      return answer.ok ? null : `${name}: HTTP ${answer.status}`;
    } catch (error) { return `${name}: ${error.name || 'no answer'}`; }             // never the address: it can hold a token
  })());
  const on = channels.enabled || {};
  if (on.ntfy) post('ntfy', channels.ntfy.url, { Title: ascii(title), Priority: priority, Tags: tag, ...(channels.ntfy.token ? { Authorization: 'Bearer ' + channels.ntfy.token } : {}) }, message);
  if (on.telegram) post('Telegram', `https://api.telegram.org/bot${channels.telegram.token}/sendMessage`, { 'Content-Type': 'application/json' }, JSON.stringify({ chat_id: channels.telegram.chat_id, text: `${title}\n${message}` }));
  if (on.webhook) post('webhook', channels.webhook.url, { 'Content-Type': 'application/json' }, JSON.stringify({ title, message, level, at: Math.floor(Date.now() / 1000) }));
  const errors = (await Promise.all(sends)).filter(Boolean);
  return { sent: sends.length > errors.length, problem: sends.length ? errors.join('; ') || null : 'No alert channel is turned on' };
}

// true: the server answers, false: Cloudflare cannot reach it, null: this address does not tell (a sign-in or a challenge in front of it)
async function answers(url) {
  try {
    const reply = await fetch(url, { redirect: 'manual', headers: { 'User-Agent': 'ATS-Monitor/1', 'Cache-Control': 'no-cache' }, cf: { cacheTtl: 0 }, signal: AbortSignal.timeout(12000) });
    if ((reply.headers.get('Location') || '').includes('cloudflareaccess.com') || reply.headers.get('cf-mitigated')) return null;
    return !(reply.status >= 520 && reply.status <= 530);
  } catch { return false; }
}

async function servers(facts) {
  const found = { up: [], down: [], unknown: [] };
  await Promise.all((facts.servers || []).map(async server => {
    const seen = await Promise.all((server.sites || []).map(answers));
    found[seen.includes(true) ? 'up' : seen.includes(false) ? 'down' : 'unknown'].push(server.name);
  }));
  for (const names of Object.values(found)) names.sort();
  return found;
}

function words(found, seconds) {
  const since = `Nothing was heard from the Monitor for ${minutes(seconds)}.`, back = 'You get a message when it is back.';
  const unseen = found.unknown.length ? ` ${list(found.unknown)} cannot be checked from outside.` : '';
  if (found.down.length && !found.up.length) return { all: true, title: 'Everything is offline: ' + list(['the Monitor', ...found.down]),
    message: `${since} ${list(found.down)} ${found.down.length > 1 ? 'do' : 'does'} not answer either, so the power or the internet is probably out there.${unseen} ${back}` };
  return { all: false, title: 'The Monitor is offline',
    message: `${since} ${found.up.length ? `${list(found.up)} still ${found.up.length > 1 ? 'answer' : 'answers'}.` : ''}${found.down.length ? ` ${list(found.down)} ${found.down.length > 1 ? 'do' : 'does'} not.` : ''}${unseen} Until it is back, no other alerts are sent and pushes wait. ${back}`.replace('  ', ' ') };
}

export async function look(env) {
  const row = await env.DB.prepare(`UPDATE state SET looked = ${NOW} WHERE id = 0 RETURNING *, ${NOW} AS now`).first();
  if (!row || !row.beat) return;
  const channels = JSON.parse(env.CHANNELS), facts = JSON.parse(row.facts || '{}'), quiet = row.now - row.beat;
  const keep = (values) => env.DB.prepare(`UPDATE state SET ${Object.keys(values).map(k => `${k} = ?`).join(', ')} WHERE id = 0`).bind(...Object.values(values)).run();
  if (row.test && row.test > (row.tested || 0)) {
    const { problem } = await deliver(channels, 'Test of the outside check', 'This came from Cloudflare, not from your Monitor. You get one like it when the Monitor and your servers go silent.', 'info');
    await keep({ tested: row.test, problem });
  }
  if (row.state === 'silent') {
    if (row.beat > row.since) {
      const { sent, problem } = await deliver(channels, 'The Monitor is back', `It was away for ${minutes(row.beat - row.since)}.`, 'recovered');
      await keep(sent ? { state: 'ok', since: row.beat, told: null, problem } : { problem });
    } else if (row.told === 'part') {                       // only the Monitor at first: say so once when the servers follow
      const text = words(await servers(facts), quiet);
      if (text.all) { const { sent, problem } = await deliver(channels, text.title, text.message, 'down'); await keep(sent ? { told: 'all', problem } : { problem }); }
    }
    return;
  }
  if (quiet < 60 * Math.max(3, Number(facts.after) || 5)) return;
  const text = words(await servers(facts), quiet), { sent, problem } = await deliver(channels, text.title, text.message, 'down');
  await keep(sent ? { state: 'silent', since: row.beat, told: text.all ? 'all' : 'part', problem } : { problem });      // not sent: tried again in a minute
}

export default { async scheduled(event, env) { await look(env); } };
