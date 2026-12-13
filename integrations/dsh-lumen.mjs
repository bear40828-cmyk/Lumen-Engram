// Native DSH overlay for isolated profiles. No npm dependencies.
import { execFile } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { isAbsolute } from 'node:path';
import { fileURLToPath } from 'node:url';

export const name = 'lumen-recall';
export const inject = ['agents'];
const runner = fileURLToPath(new URL('./lumen_hook.py', import.meta.url));
const text = msg => (msg?.content ?? []).filter(b => b.type === 'text' && typeof b.text === 'string')
  .map(b => b.text).join('\n').trim();
const human = msg => msg?.role === 'user' && msg.source?.kind === 'user';

// The common "im-" prefix is not an identity. Resolve the platform trigger and
// only match deliveries containing that exact sequence in this private chat.
function imReader(ctx, config, id, messages) {
  const { chatKey, senderId } = config;
  const im = ctx.get?.('im') ?? ctx.im;
  const record = im.sessions.get(id);
  const trigger = im.sessions.trigger(id);
  if (!record || record.parent || record.ephemeral || record.bindings?.length !== 1
      || record.bindings[0].chat !== chatKey || !trigger || trigger.command) return;
  const allowed = m => m?.chat?.key === chatKey && m.via === 'platform'
    && m.sender?.self === false && m.sender.id === senderId;
  const sequence = m => {
    if (m?.role !== 'user' || m.source?.kind !== 'im' || m.source.form !== 'relay') return;
    const all = [...text(m).matchAll(/<im-message seq="(\d+)"/g)];
    if (all.length) return Number(all.at(-1)[1]);
  };
  if (!allowed(trigger) || !messages.some(m => sequence(m) === trigger.seq)) return;
  return {
    prompt: trigger.text,
    read(m) {
      const seq = sequence(m);
      if (!seq || seq >= trigger.seq) return;
      const prior = im.history.after(chatKey, seq - 1, 1)[0];
      if (allowed(prior) && prior.seq === seq && !prior.command) return prior.text;
    },
  };
}

export async function recent(session, im) {
  const from = Math.max(0, (session.seq ?? 0) - 4096);
  const rows = session.readEvents ? await session.readEvents(from) : session.events?.slice(-4096) ?? [];
  const history = [];
  for (let i = rows.length - 1; i >= 0 && history.length < 12; --i) {
    const { type, data } = rows[i];
    let value;
    if (type === 'user/message') value = im ? im.read(data) : human(data) ? text(data) : '';
    if (type === 'assistant/message' && !data.interrupted && data.message?.source?.kind === 'model')
      value = text(data.message);
    if (value) history.push(value.slice(0, 1024));
  }
  return history.reverse();
}

function invoke(python, args, payload, timeout, signal) {
  return new Promise(resolve => {
    const child = execFile(python, args, {
      timeout, signal, windowsHide: true, killSignal: 'SIGKILL', maxBuffer: 131072, encoding: 'utf8',
    }, (err, raw) => {
      if (err) return resolve('');
      try {
        const out = JSON.parse(raw).hookSpecificOutput;
        resolve(out?.hookEventName === 'UserPromptSubmit' && typeof out.additionalContext === 'string'
          ? out.additionalContext : '');
      } catch { resolve(''); }
    });
    child.stdin?.on('error', () => {}).end(JSON.stringify(payload));
  });
}

export function apply(ctx, config) {
  const { python, workspace, sessionPrefix, timeout = 8, handoff, nightlySubject, trace } = config;
  if (![python, workspace].every(x => typeof x === 'string' && isAbsolute(x))
      || typeof sessionPrefix !== 'string' || !sessionPrefix.trim()
      || !Number.isFinite(timeout) || timeout <= 0 || timeout > 60)
    throw new Error('Lumen requires absolute python/workspace, sessionPrefix and timeout in (0,60]');
  const isIM = config.chatKey != null || config.senderId != null;
  if (isIM && ![config.chatKey, config.senderId].every(x => typeof x === 'string' && x.trim()))
    throw new Error('Specify both chatKey and senderId for IM');
  const args = [runner, '--client', 'dsh', '--workspace', workspace, '--prefix=' + sessionPrefix,
    '--timeout', String(timeout)];
  if (handoff) args.push('--handoff');
  if (nightlySubject) args.push('--nightly-subject', nightlySubject);
  if (trace) args.push('--trace');
  // rc.1 announces source on session-start, newer hosts on created. Defer opening
  // until the first accepted human message so it cannot race prompt assembly.
  const fresh = new WeakSet();
  function started({ agent, source }) {
    if (source === 'startup') fresh.add(agent);
    else if (source) fresh.delete(agent);
  }
  ctx.on('agent/created', started);
  ctx.on('agent/session-start', started);
  ctx.on('agent/pre-step', async ({ agent, signal }, next) => {
    const decision = await next();
    if (decision.kind !== 'enter' || signal?.aborted) return decision;
    try {
      const session = agent.session, h = session.header;
      if (h.parentSession || h.isSeeded || h.delegationDepth > 0 || !h.id.startsWith(sessionPrefix))
        return decision;
      const im = isIM ? imReader(ctx, config, h.id, decision.messages) : undefined;
      if ((isIM || h.id.startsWith('im-')) && !im) return decision;
      const prompt = im ? im.prompt : decision.messages.filter(human).map(text).filter(Boolean).join('\n');
      if (!prompt || prompt.length > 65536) return decision;
      const directory = ctx.get?.('workingDirectory') ?? ctx.workingDirectory;
      const cwd = directory?.ensure ? await directory.ensure(agent, signal) : h.cwd;
      const dialogue = await recent(session, im).catch(() => []);
      const output = await invoke(python, args, {
        hook_event_name: 'UserPromptSubmit', session_id: h.id, cwd, prompt,
        dialogue, startup: fresh.has(agent),
      }, (timeout + 4) * 1000, signal);
      fresh.delete(agent);
      if (!output || signal?.aborted) return decision;
      const msg = { id: randomUUID(), role: 'user', source: { kind: 'plugin', plugin: name },
        content: [{ type: 'text', text: output }] };
      return { ...decision, messages: [...decision.messages, msg] };
    } catch { return decision; }
  });
}
