let screenContext,pathContext,seasonalityContext,priorityContext,screenData,lastProof;
self.onmessage=event=>{const m=event.data;try{if(m.type==='init'){screenContext=new CandleScreen.Context(m.data);seasonalityContext=new CandleSeasonality.Context(m.data,screenContext);priorityContext=null;screenData=m.data;pathContext=null;lastProof=null;return;}
  const key=JSON.stringify([m.query,m.evidenceKey]);let result;
  if(m.type==='priorities'||m.type==='priorities_evidence'){priorityContext??=new CandlePriorities.Context(screenData,screenContext);result=m.type==='priorities'?priorityContext.build(m.options):priorityContext.evidence(m.options,m.scope,m.evidenceKey);}
  else if(m.type==='seasonality')result=seasonalityContext.query(m.query,m.evidenceKey);
  else if(m.type==='path'){if(!lastProof||lastProof.key!==key)lastProof={key,value:screenContext.query(m.query,m.evidenceKey)};if(!pathContext)pathContext=new CandlePath.Context(screenData);result=pathContext.analyze(lastProof.value.evidence,m.query.unit,m.query.model,m.options);}
  else{result=screenContext.query(m.query,m.evidenceKey);if(m.evidenceKey!==undefined)lastProof={key,value:result};}
  self.postMessage({id:m.id,result});
}catch(error){self.postMessage({id:m.id,error:error.message});}};
