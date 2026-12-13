import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';
const [python, plugin, workspace, question, expected] = process.argv.slice(2);
const { apply, recent } = await import(pathToFileURL(plugin));
const msg = (text, kind = 'user') => ({ role: 'user', source: {kind}, content: [{type:'text', text}] });
const events = [{type:'user/message',data:msg('previous')}, {type:'user/message',data:msg('echo','plugin')},
  {type:'assistant/message',data:{message:{...msg('answer','model'),role:'assistant'}}}];
const agent = {session:{header:{cwd:workspace,id:'fixture-123'}, events}};
assert.deepEqual(await recent(agent.session), ['previous','answer']);
assert.deepEqual(await recent({ readEvents:async()=>events }), ['previous','answer']);
const hooks = {};
const ctx = {on(name, handler) { hooks[name]=handler; }};
const config = {python, workspace, sessionPrefix:'fixture-', trace:true};
apply(ctx, config);
hooks['agent/created']({agent,source:'startup'});
async function run(messages, decision = 'enter') {
  return hooks['agent/pre-step']({agent, messages},async()=>({kind:decision,messages,keep:true}));
}
assert.equal((await run([msg(question)],'reject')).kind,'reject');
assert.equal((await run([msg(question,'plugin')])).messages.length,1);
agent.session.header.parentSession = 'parent';
assert.equal((await run([msg(question)])).messages.length,1);
delete agent.session.header.parentSession;
const result = await run([msg(question)]);
assert.equal(result.keep,true);
assert.equal(result.messages.length,2);
assert.equal(result.messages[1].source.kind,'plugin');
assert.ok(result.messages[1].content[0].text.includes(expected));
const trigger = {seq:8, via:'platform',sender:{self:false,id:'other'},chat:{key:'bot|direct'},text:question};
ctx.im={sessions:{get:()=>({bindings:[{chat:'bot|direct'}]}),trigger:()=>trigger}};
apply(ctx,{...config,sessionPrefix:'im-',chatKey:'bot|direct',senderId:'owner'});
agent.session.header.id='im-123';
const relay = msg('<im-message seq="8" from="name">test</im-message>','im');
relay.source.form='relay';
assert.equal((await run([relay])).messages.length,1);
trigger.sender.id='owner';
trigger.text='你还记得我上次提到的未登记动物吗？';
assert.equal((await run([relay])).messages.length,2);
