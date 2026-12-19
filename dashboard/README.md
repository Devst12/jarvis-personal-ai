# JARVIS Dashboard

The dashboard uses Next.js App Router, TypeScript, and Tailwind. Install Node.js 20.9 or later (current LTS recommended).

From this directory:

```powershell
npm install
npm run build
npm start
```

The production server binds to `127.0.0.1:3000`. Start the JARVIS backend first, then sign in with the `API_TOKEN` from the project root `.env` file. The token is verified by the Next.js server and stored in an httpOnly cookie; browser JavaScript never receives it.
