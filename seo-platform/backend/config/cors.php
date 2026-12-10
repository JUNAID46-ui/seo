<?php
return [
    // Fonts (api/fonts/*) are public OFL files and send their own wildcard header,
    // so the sandboxed preview iframe (origin "null") can load them.
    // Every route the Studio calls from the browser must be listed, or the browser blocks it. The
    // AI chat, intelligence, lookup, import, template, MLOps and acquisition routes were missing, so
    // those panels failed whenever the Studio and the API ran on different origins (always in Docker).
    'paths' => [
        'api/health', 'api/options', 'api/covers', 'api/preview-html', 'api/generate-pdf', 'up',
        'api/ai-chat', 'api/ai-chat/*', 'api/business-lookup', 'api/import-data', 'api/templates', 'api/templates/*',
        'api/intelligence/*', 'api/mlops/*', 'api/business-research', 'api/business-identity/*',
        'api/data-acquisition', 'api/data-acquisition/*', 'api/businesses/*', 'api/providers', 'api/providers/*', 'api/graph/*',
    ],
    'allowed_methods' => ['GET', 'POST', 'OPTIONS'],
    'allowed_origins' => array_filter(array_map('trim', explode(',', env('CORS_ALLOWED_ORIGINS', 'http://localhost:5173')))),
    'allowed_origins_patterns' => [],
    'allowed_headers' => ['Accept', 'Content-Type', 'X-Requested-With', 'Authorization', 'X-Tenant-Id'],
    'exposed_headers' => ['Content-Disposition'],
    'max_age' => 600,
    'supports_credentials' => false,
];
