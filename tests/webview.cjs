/* Development-only syntax and browser API compatibility check. */
const path = require('node:path');
const fs = require('node:fs');
const prefix = path.resolve('generated/compat/node_modules');
const { ESLint } = require(path.join(prefix,'eslint'));
const compat = require(path.join(prefix,'eslint-plugin-compat'));

async function check() {
  process.env.BROWSERSLIST = 'Chrome 60, Chrome 74';
  const engine = new ESLint({
    overrideConfigFile:true,
    overrideConfig:{
      plugins:{compat:compat.default || compat},
      rules:{'compat/compat':'error'},
      languageOptions:{ecmaVersion:5,sourceType:'script'}
    }
  });
  const result = await engine.lintFiles(['wallpanel/host.js','wallpanel/longpress.js','wallpanel/alarm-host.js','wallpanel/intercom-host.js','dashboards/schlafzimmer/intercom-client.js','wallpanel/client.js','wallpanel/example/dashboard.js']);
  const form = fs.readFileSync('wallpanel/report.html', 'utf8');
  const script = form.match(/<script>([\s\S]*?)<\/script>/)[1];
  result.push(...await engine.lintText(script,{filePath:'wallpanel/report.js'}));
  if (result.some(r=>r.errorCount+r.warningCount)) {
    console.error((await engine.loadFormatter('stylish')).format(result));
    process.exitCode = 1;
  } else console.log('ES5 and Chrome 60/74 static API checks passed');
}
check().catch(e=>{console.error(e);process.exitCode=1;});
