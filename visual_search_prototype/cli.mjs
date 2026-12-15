// node cli.mjs trials annotation.json [options.json]
// node cli.mjs score downloaded-results.json
import {readFile} from 'node:fs/promises';
import {generateTrials,score} from './core.mjs';
const [command,file,optionsFile]=process.argv.slice(2);
if(!file || !['trials','score'].includes(command))throw Error('Use: node cli.mjs trials annotation.json [options.json] | score results.json');
const data=JSON.parse(await readFile(file,'utf8'));
const options=optionsFile?JSON.parse(await readFile(optionsFile,'utf8')):data.settings || {};
const result=command==='trials'?generateTrials(data,options):data.results.map(row=>({trialId:row.trial.id,practice:row.trial.practice,...score(row.trial,row.response,row.config.tolerance)}));
console.log(JSON.stringify(result,null,2));
