import {createRequire} from 'node:module'
const load=createRequire(new URL('../.fixtures/lite/package.json',import.meta.url))
const {PGlite}=load('@electric-sql/pglite')
const {PGLiteSocketServer}=load('@electric-sql/pglite-socket')
const db=await PGlite.create()
await new PGLiteSocketServer({db,port:Number(process.argv[2]),host:'127.0.0.1'}).start()
