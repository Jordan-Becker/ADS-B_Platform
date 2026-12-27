// Local browser test only. Use real HTTP requests, response headers and cookies.
import { createServer } from 'node:https'
import { readFileSync } from 'node:fs'
import { DatabaseSync } from 'node:sqlite'
import { createHash, randomBytes } from 'node:crypto'
import worker from './worker.mjs'

const sql = new DatabaseSync(':memory:')
const DB = {
  prepare(query) {
    const stmt = sql.prepare(query)
    let params = []
    return {
      bind(...values) { params = values; return this },
      async all() { return {results:stmt.all(...params)} },
      async first() { return stmt.get(...params) || null },
      async run() { return {meta:stmt.run(...params)} }
    }
  }
}
const random = bytes => randomBytes(bytes).toString('hex')
const password = random(32)
const env = {
  DB, OWNER_SHA256:createHash('sha256').update(password).digest('hex'),
  SHOP_SHA256:random(32), INSTALL_TAG:random(16)
}
const [key, cert] = process.argv.slice(2)
const server = createServer({key:readFileSync(key), cert:readFileSync(cert)}, async (req,res)=>{
  const host = '127.0.0.1:' + server.address().port
  if (req.headers.host !== host || !req.url.startsWith('/')) return res.writeHead(400).end()
  const method = req.method
  const chunks = []
  for await (const chunk of req) chunks.push(chunk)
  const body = method === 'POST' ? Buffer.concat(chunks) : undefined
  const request = new Request('https://' + host + req.url, {method,headers:req.headers,body})
  const result = await worker.fetch(request,env)
  res.writeHead(result.status,Object.fromEntries(result.headers))
  res.end(Buffer.from(await result.arrayBuffer()))
})
server.listen(0,'127.0.0.1',()=>{
  // The test reads this pipe privately. No Cloudflare credentials are involved.
  console.log(JSON.stringify({origin:'https://127.0.0.1:'+server.address().port,password}))
})
