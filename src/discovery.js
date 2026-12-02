const path=require('node:path');
const fs=require('node:fs/promises');
const {execFile}=require('node:child_process');
const {promisify}=require('node:util');
const exec=promisify(execFile);
const norm=s=>String(s||'').toLowerCase().replace(/[^a-z0-9]/g,'');
async function valid(p){if(!p||!path.isAbsolute(p)||!p.toLowerCase().endsWith('.exe')||/unins(?:tall|\d+)|setup|update\.exe/i.test(path.basename(p)))return false;try{return (await fs.stat(p)).isFile()}catch{return false}}
async function findExecutable(a){
 const wanted=norm(a.name), names=new Set([wanted,wanted+'exe']);
 const matches=p=>names.has(norm(path.basename(p,'.exe')));
 const candidates=[];
 const roots=[process.env.LOCALAPPDATA&&path.join(process.env.LOCALAPPDATA,'Programs'),process.env.ProgramFiles,process.env['ProgramFiles(x86)']].filter(Boolean);
 try{const script=`$ErrorActionPreference='SilentlyContinue'; $keys=@('HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*','HKLM:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*','HKLM:\\Software\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*'); @(Get-ItemProperty $keys | Select-Object DisplayName,InstallLocation,DisplayIcon) | ConvertTo-Json -Compress`;
 const {stdout}=await exec('powershell.exe',['-NoProfile','-NonInteractive','-Command',script],{windowsHide:true,timeout:15000,maxBuffer:4*1024*1024});
 const rows=JSON.parse(stdout||'[]');for(const r of (Array.isArray(rows)?rows:[rows])){if(norm(r.DisplayName)!==wanted)continue;let icon=String(r.DisplayIcon||'').replace(/,\s*-?\d+$/,'').replace(/^"|"$/g,'');if(icon)candidates.push(icon);if(r.InstallLocation)roots.unshift(r.InstallLocation.replace(/^"|"$/g,''));}
 }catch{}
 for(const p of candidates)if(await valid(p))return p;
 for(const root of roots){try{const entries=await fs.readdir(root,{withFileTypes:true});for(const e of entries){const p=path.join(root,e.name);if(e.isFile()&&matches(p)&&await valid(p))return p;if(e.isDirectory()&&norm(e.name).startsWith(wanted)){for(const f of await fs.readdir(p,{withFileTypes:true})){const q=path.join(p,f.name);if(f.isFile()&&matches(q)&&await valid(q))return q;}}}}catch{}}
 return null;
}
module.exports={findExecutable,valid};
