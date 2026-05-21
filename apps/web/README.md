# harnessGraph Web

Next.js frontend for the harnessGraph web service.

The app talks to the FastAPI backend using only browser-safe public environment variables:

- `NEXT_PUBLIC_API_BASE_URL`
- `NEXT_PUBLIC_WS_BASE_URL`

Write requests may include a local development auth token entered in the browser. Do not place backend secrets in frontend environment files.
