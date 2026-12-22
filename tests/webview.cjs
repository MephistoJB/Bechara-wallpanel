/* Development-only syntax and browser API compatibility check. */
const path = require('node:path');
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
  const result = await engine.lintFiles(['wallpanel/host.js','wallpanel/client.js','wallpanel/example/dashboard.js']);
  if (result.some(r=>r.errorCount+r.warningCount)) {
    console.error((await engine.loadFormatter('stylish')).format(result));
    process.exitCode = 1;
  } else console.log('ES5 and Chrome 60/74 static API checks passed');
}
check().catch(e=>{console.error(e);process.exitCode=1;});
