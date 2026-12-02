{
	"id": "",
	"lang": "go",
	"global_cors": {
		"allow_origins_with_credentials": [
			"http://localhost:3000",
			"http://localhost:*",
			"http://127.0.0.1:*",
			"https://techdesk-kappa.vercel.app",
			"https://techdesk-ai.vercel.app"
		],
		"allow_origins_without_credentials": [
			"http://localhost:3000",
			"http://localhost:*",
			"http://127.0.0.1:*",
			"https://techdesk-kappa.vercel.app",
			"https://techdesk-ai.vercel.app"
		],
		"allow_headers": [
			"Authorization",
			"Content-Type",
			"X-Demo-Access-Code",
			"X-Chat-Session-Id"
		],
		"expose_headers": ["Retry-After"]
	}
}
