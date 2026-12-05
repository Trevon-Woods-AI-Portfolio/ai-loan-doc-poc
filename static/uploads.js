/* Upload helpers use the existing authenticated API and escaped rendering. */
let lastUpload=null,uploading=false,uploadLoan='';

function uploadPanel(){
  const loans=state.loans.filter(l=>l.status==='open');
  const chosen=uploadLoan||selected||loans[0]?.id;
  return `<section class="panel upload-panel" id="upload-panel"><div class="panel-top"><div><h2>Upload a document and see the score</h2><p>Associate a synthetic document with an open file. The model uses that file’s status too.</p></div></div><form id="upload-form"><div class="upload-fields"><div><label for="upload-loan">Loan file</label><select id="upload-loan" required>${loans.map(l=>`<option value="${esc(l.id)}" ${l.id===chosen?'selected':''}>${esc(l.id)} — ${esc(l.loan_type)}</option>`).join('')}</select></div><div><label for="upload-file">Synthetic document</label><input id="upload-file" type="file" accept=".txt,.pdf,.docx" required aria-describedby="upload-help"></div><button id="upload-submit" type="submit">Analyze document</button></div><p id="upload-help" class="small">TXT, text-based PDF or DOCX. Maximum 2 MB and 20 PDF pages. Scanned images need OCR. Use synthetic files only.</p><p id="upload-error" class="finding" role="alert"></p></form></section>${lastUpload?uploadPrediction(lastUpload):''}`;
}

function uploadPrediction(r){
  const d=r.document,done=d.state==='verified';
  const before=r.confirmed_score,after=r.provisional_score;
  const features={stage_age_hours:'Current stage age (hours)',hours_to_closing:'Time to target close (hours)',missing_doc_count:'Missing verified document types',external_wait:'Outside-party wait flag',unresolved_conditions:'Unresolved conditions',prior_followups:'Previous follow-ups'};
  const format=x=>Number.isInteger(x)?String(x):Number(x).toFixed(1);
  const explanation=d.state==='rejected'?'You rejected this finding. It contributes no new verified document type.':done?'You verified this finding. The confirmed pipeline score now reflects the verified document set.':!r.can_reduce_missing_types?'This file needs manual review or adds no recognized required type, so this upload does not reduce the missing-document input.':'This preview assumes you verify the recognized document type. The confirmed pipeline score stays unchanged until then.';
  return `<section class="panel prediction-panel" id="upload-prediction" aria-live="polite"><div class="panel-top"><div><p class="eyebrow">LOCAL MACHINE LEARNING</p><h2>${esc(d.filename)}</h2><p>${esc(r.loan_id)} ${badge(d.state)} · ${esc(d.result.upload?.extractor||'text intake')}</p></div></div><div class="prediction-scores"><div><p class="small">Current confirmed priority</p><strong>${before.toFixed(1)}<span>/100</span></strong></div><div><p class="small">${done?'Priority after your verification':'Provisional priority if verified'}</p><strong>${after.toFixed(1)}<span>/100</span></strong></div></div><p class="small">Higher scores mean more follow-up need under the synthetic model. This is not a loan approval or document-authenticity prediction.</p><div class="callout">${esc(explanation)}</div><div class="grid-2 upload-analysis"><div><h3>Document checks</h3><p class="small">Programmed text/date checks, separate from the ML score.</p><p><strong>Recognized type:</strong> ${esc(human(d.result.document_type))}</p>${d.result.findings.length?d.result.findings.map(f=>`<p class="finding">${esc(f)}</p>`).join(''):'<p>No configured rule flagged an issue. Review the source before verifying.</p>'}<details><summary class="small">Read extracted source text</summary><pre>${esc(d.content)}</pre></details>${d.state==='pending'?`<div class="buttons"><button data-doc="${d.id}" data-decision="verified">Verify findings</button><button class="reject" data-doc="${d.id}" data-decision="rejected">Reject finding</button></div>`:''}</div><div><h3>Inputs used for this prediction</h3><div class="table-scroll"><table><thead><tr><th>Model input</th><th>Confirmed</th><th>If verified</th></tr></thead><tbody>${Object.entries(features).map(([k,label])=>`<tr><td>${esc(label)}</td><td>${format(r.confirmed_features[k])}</td><td>${format(r.provisional_features[k])}</td></tr>`).join('')}</tbody></table></div></div></div></section>`;
}

function fileBase64(file){return new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(String(r.result).split(',')[1]);r.onerror=()=>reject(Error('The selected file could not be read'));r.readAsDataURL(file);});}

document.addEventListener('change',e=>{if(e.target.id==='upload-loan')uploadLoan=e.target.value;});
document.addEventListener('submit',async e=>{
  if(e.target.id!=='upload-form')return;
  e.preventDefault();if(uploading)return;
  const file=$('#upload-file').files[0],button=$('#upload-submit');
  try{
    if(!file)throw Error('Select a document first');
    if(file.size>2000000||file.size===0)throw Error('Choose a nonempty file no larger than 2 MB');
    if(!/\.(txt|pdf|docx)$/i.test(file.name))throw Error('Choose TXT, text-based PDF or DOCX');
    uploading=true;button.disabled=true;button.textContent='Analyzing…';$('#upload-error').textContent='';
    uploadLoan=$('#upload-loan').value;
    const response=await api('/api/document/upload',{loan_id:uploadLoan,filename:file.name,content_base64:await fileBase64(file)});
    lastUpload=response.result;tab='review';await load();
    notice(response.result.duplicate?'This document is already in the file. Showing its current findings and score.':'Upload analyzed. Findings are pending your review; the score preview is provisional.');
    $('#upload-prediction')?.scrollIntoView({behavior:'smooth',block:'start'});
  }catch(err){const error=$('#upload-error');if(error)error.textContent=err.message;notice(err.message,true);}
  finally{uploading=false;if(button.isConnected){button.disabled=false;button.textContent='Analyze document';}}
});

$('#upload-nav').onclick=()=>{tab='review';render();$('#upload-panel')?.scrollIntoView({behavior:'smooth',block:'start'});$('#upload-loan')?.focus();};
