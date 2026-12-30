import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

const backend = process.env.TMI_BACKEND_URL ?? 'http://127.0.0.1:8001'

// 계정 성장 분석 모의 응답은 vite 개발 서버(serve)에서만 켠다. 빌드는 모드·NODE_ENV와 관계없이 false로 고정해
// 모의 모듈이 번들에서 빠진다. 시험(mode test)도 끄고, 시험은 모의 모듈을 직접 불러온다.
export const creatorMock = (command, mode, env = process.env) =>
  command === 'serve' && mode !== 'test' && env.VITE_CREATOR_MOCK === '1'

export default defineConfig(({ command, mode }) => ({
  plugins: [vue()],
  define: { __CREATOR_MOCK__: JSON.stringify(creatorMock(command, mode)) },
  server: {
    port: 5174,
    proxy: {
      '/api': { target: backend, ws: false },
      '/media': {
        target: process.env.TMI_MEDIA_URL ?? (process.env.TMI_STORAGE_BACKEND === 's3' ? 'http://backend:8000' : backend),
        configure(proxy) {
          proxy.on('proxyReq', request => {
            request.removeHeader('cookie')
            request.removeHeader('authorization')
            request.removeHeader('proxy-authorization')
          })
        },
      },
    },
  },
}))
