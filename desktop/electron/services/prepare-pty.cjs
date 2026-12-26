// npm strips the execute bit from node-pty's bundled macOS spawn helper.
if(process.platform==='darwin'){
  const fs=require('node:fs')
  const base=require('node:path').dirname(require.resolve('node-pty/package.json'))
  for(const dir of ['build/Release','prebuilds/darwin-'+process.arch]){
    const helper=base+'/'+dir+'/spawn-helper'
    if(fs.existsSync(helper))fs.chmodSync(helper,0o755)
  }
}
