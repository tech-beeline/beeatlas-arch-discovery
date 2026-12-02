import { fileURLToPath, URL } from 'node:url';

import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

const alias = {
    api: fileURLToPath(new URL('./src/api', import.meta.url)),
    utils: fileURLToPath(new URL('./src/utils', import.meta.url)),
    types: fileURLToPath(new URL('./src/types', import.meta.url)),
    styles: fileURLToPath(new URL('./src/styles', import.meta.url)),
    components: fileURLToPath(new URL('./src/components', import.meta.url)),
    features: fileURLToPath(new URL('./src/features', import.meta.url)),
    stores: fileURLToPath(new URL('./src/stores', import.meta.url)),
    router: fileURLToPath(new URL('./src/router', import.meta.url)),
    hooks: fileURLToPath(new URL('./src/hooks', import.meta.url)),
    pages: fileURLToPath(new URL('./src/pages', import.meta.url)),
};

export default defineConfig({
    plugins: [react()],
    resolve: { alias },
    server: {
        port: 5173,
        proxy: {
            '/api': 'http://localhost:8081',
            '/health': 'http://localhost:8081',
        },
    },
});
