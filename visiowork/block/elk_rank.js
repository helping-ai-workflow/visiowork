// Runs one ELK layout (elkjs) for visiowork: a graph in ELK JSON on stdin, the laid-out graph on stdout.
// elkjs is an optional dependency: `npm install` in the plugin directory puts it in node_modules/, or set VISIOWORK_ELKJS to the
// folder that holds it. Exit 3: elkjs not found; exit 2: the layout failed.
'use strict';

let ELK;
try {
  ELK = require(process.env.VISIOWORK_ELKJS || 'elkjs');
} catch (e) {
  process.stderr.write('elkjs not found: ' + (e && e.message ? e.message.split('\n')[0] : e) + '\n');
  process.exit(3);
}

let text = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', (d) => { text += d; });
process.stdin.on('end', () => {
  let graph;
  try {
    graph = JSON.parse(text);
  } catch (e) {
    process.stderr.write('bad graph: ' + e.message + '\n');
    process.exit(2);
  }
  new ELK().layout(graph).then(
    (res) => { process.stdout.write(JSON.stringify(res)); },
    (err) => { process.stderr.write(String((err && err.message) || err) + '\n'); process.exit(2); });
});
