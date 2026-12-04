import { createServer, type Plugin } from 'vite'
import type { PageMeta } from './src/seo'

function escapeHtml(value: string) {
  return value.replaceAll('&', '&amp;').replaceAll('"', '&quot;')
    .replaceAll('<', '&lt;').replaceAll('>', '&gt;')
}

function routeHead(meta: PageMeta, url?: string) {
  const title = escapeHtml(meta.title)
  const description = escapeHtml(meta.description)
  return [
    `<title>${title}</title>`,
    `<meta name="description" content="${description}">`,
    `<meta property="og:title" content="${title}">`,
    `<meta property="og:description" content="${description}">`,
    `<meta name="twitter:title" content="${title}">`,
    `<meta name="twitter:description" content="${description}">`,
    url && `<link rel="canonical" href="${escapeHtml(url)}">`,
    url && `<meta property="og:url" content="${escapeHtml(url)}">`,
    meta.noindex && '<meta name="robots" content="noindex, follow">',
    ...(meta.jsonLd?.() ?? []).map(node =>
      `<script type="application/ld+json" data-seo-jsonld>${JSON.stringify(node).replaceAll('<', '\\u003c')}</script>`),
  ].filter(Boolean).join('\n')
}

export function publicPagesPlugin(): Plugin {
  return {
    name: 'soundinked-public-pages',
    apply: 'build',
    enforce: 'post',
    async generateBundle(_, bundle) {
      const index = bundle['index.html']
      if (index?.type !== 'asset') throw new Error('Missing HTML template')
      const template = String(index.source)
      const server = await createServer({
        configFile: false,
        server: { middlewareMode: true, hmr: false, watch: null },
        appType: 'custom',
      })
      try {
        const { PAGE_META, SITE_ORIGIN, FALLBACK } = await server.ssrLoadModule('/src/seo.ts')
        const { renderPublicBody } = await server.ssrLoadModule('/src/publicSeoBody.tsx')
        const head = /<!-- route-head:start -->[\s\S]*?<!-- route-head:end -->/
        const body = /<!-- route-body:start -->[\s\S]*?<!-- route-body:end -->/
        if (!head.test(template) || !body.test(template)) throw new Error('Missing route template markers')
        this.emitFile({ type: 'asset', fileName: 'app-shell.html', source: template.replace(head, () => routeHead(FALLBACK)) })
        this.emitFile({
          type: 'asset', fileName: '404.html',
          source: template.replace(head, () => routeHead({ ...FALLBACK, title: 'Page not found — SoundInked' }))
            .replace(body, () => renderPublicBody('/404')),
        })
        for (const [path, meta] of Object.entries<PageMeta>(PAGE_META)) {
          const url = SITE_ORIGIN + (meta.canonical ?? path)
          let html = template.replace(head, () => routeHead(meta, url))
          if (!meta.noindex) html = html.replace(body, () => renderPublicBody(path))
          if (path === '/') index.source = html
          else this.emitFile({ type: 'asset', fileName: path.slice(1) + '/index.html', source: html })
        }
      } finally {
        await server.close()
      }
    },
  }
}
