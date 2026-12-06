import { defineConfig } from 'vite'
import type { Plugin } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdir, writeFile } from 'node:fs/promises'
import { resolve } from 'node:path'

function fireSafeModelWriter(): Plugin {
  return {
    name: 'firesafe-model-writer',
    configureServer(server) {
      const generatedDir = resolve(process.cwd(), 'generated')
      const outputFile = resolve(generatedDir, 'current-building-model.js')
      server.watcher.unwatch(generatedDir)
      server.middlewares.use('/__firesafe/save-model', (request, response, next) => {
        if (request.method !== 'POST') { next(); return }
        const chunks: Buffer[] = []
        let total = 0
        request.on('data', (chunk: Buffer) => {
          total += chunk.length
          if (total > 15 * 1024 * 1024) request.destroy(new Error('模型数据超过 15 MB 限制'))
          else chunks.push(chunk)
        })
        request.on('end', async () => {
          try {
            const payload = JSON.parse(Buffer.concat(chunks).toString('utf8')) as { model?: { schema?: string }; moduleCode?: string }
            if (payload.model?.schema !== 'firesafe-building-model@2' || typeof payload.moduleCode !== 'string') throw new Error('建筑模型数据格式不正确')
            await mkdir(generatedDir, { recursive: true })
            await writeFile(outputFile, payload.moduleCode, 'utf8')
            response.statusCode = 200
            response.setHeader('Content-Type', 'application/json; charset=utf-8')
            response.end(JSON.stringify({ path: 'generated/current-building-model.js' }))
          } catch (error) {
            response.statusCode = 400
            response.setHeader('Content-Type', 'application/json; charset=utf-8')
            response.end(JSON.stringify({ error: error instanceof Error ? error.message : '保存模型失败' }))
          }
        })
      })
    },
  }
}

export default defineConfig({
  plugins: [vue(), fireSafeModelWriter()],
  server: { port: 5173 },
})
