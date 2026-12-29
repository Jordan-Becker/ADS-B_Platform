// Standard library only. Keep all UI routes behind the same Worker.
import {readFileSync,writeFileSync} from 'node:fs'
const sources = ['index.html','app.js','style.css','login.html','login.js']
const files = Object.fromEntries(sources.map(n => [n, readFileSync(new URL('web/'+n,import.meta.url),'utf8')]))
writeFileSync(new URL('assets.mjs', import.meta.url),'export const files = '+JSON.stringify(files)+'\n')
