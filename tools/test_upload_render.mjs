// Test actual UI rendering helpers against the authenticated HTTP fixture.
// This is not a browser/layout acceptance test.
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import {fileURLToPath} from 'node:url';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const fixture=JSON.parse(fs.readFileSync(path.join(root,'artifacts/upload_demo_result.json'),'utf8'));
const fakeElement={classList:{add(){},remove(){}},hidden:false,addEventListener(){}};
const context=vm.createContext({document:{querySelector(){return fakeElement;},addEventListener(){}},setInterval(){},console,fixture});
vm.runInContext(fs.readFileSync(path.join(root,'static/app.js'),'utf8')+'\n'+fs.readFileSync(path.join(root,'static/uploads.js'),'utf8'),context);
vm.runInContext('state=fixture.state_before_review;lastUpload=fixture.result_before_review;',context);
const markup=vm.runInContext('uploadPanel()',context);
assert.match(markup,/id="upload-form"/);
assert.match(markup,/type="file"/);
assert.match(markup,/Provisional priority if verified/);
assert.ok(markup.includes(fixture.result_before_review.confirmed_score.toFixed(1)));
assert.ok(markup.includes(fixture.result_before_review.provisional_score.toFixed(1)));
vm.runInContext('lastUpload=fixture.result_after_review;',context);
assert.match(vm.runInContext('uploadPrediction(lastUpload)',context),/Priority after your verification/);
vm.runInContext('lastUpload.document.filename="<script>alert(1)</script>";',context);
const escaped=vm.runInContext('uploadPrediction(lastUpload)',context);
assert.ok(!escaped.includes('<script>'));
assert.ok(escaped.includes('&lt;script&gt;'));
const result={status:'passed',checks:8,scope:'UI rendering helpers using a real HTTP prediction fixture; not a browser acceptance test'};
fs.writeFileSync(path.join(root,'artifacts/upload_render_results.json'),JSON.stringify(result,null,2));
console.log(JSON.stringify(result,null,2));
