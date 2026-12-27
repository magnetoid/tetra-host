export type Doc = { slug: string; title: string; summary: string; sections: { heading: string; lines: string[] }[] }

/** The pages under /docs, for people who run or change Tetra Host. `code` goes between backticks. */
export const DOCS: Doc[] = [
  {
    slug: "getting-started",
    title: "Getting started",
    summary: "Run the panel on your own computer.",
    sections: [
      { heading: "What you need", lines: [
        "Python 3.11 or newer, Node.js 22 or newer, and pnpm.",
        "Docker, to deploy apps. Mailcow and Cloudflare are optional.",
      ] },
      { heading: "Backend", lines: [
        "Make a virtual environment and install with `pip install -e \".[dev]\"`.",
        "Copy `.env.example` to `.env`. Its values are fine for a computer of your own.",
        "Start it with `uvicorn app.main:app --reload --port 8088`.",
        "Make the first admin with `bash scripts/bootstrap-admin.sh`.",
      ] },
      { heading: "Console", lines: [
        "Run `pnpm install`, then `pnpm console:dev`, and open `http://localhost:3100`.",
        "To look around without a backend, use `TETRA_SAMPLE_DATA=1 pnpm console:dev`.",
      ] },
    ],
  },
  {
    slug: "architecture",
    title: "Architecture",
    summary: "How the console, the backend and the services behind them fit together.",
    sections: [
      { heading: "The parts", lines: [
        "The backend decides everything: who may do what, which team owns what, and how apps are deployed.",
        "The console, the `tetra` command line tool and the MCP server for AI agents all use the same API, `/api/v1`.",
        "Claude and other AI apps connect at the panel's address `/mcp`. Each person signs in from the app, or makes a key for it. Your account, AI apps, says how.",
        "The console's server keeps your session in a cookie that scripts in the browser can't read.",
      ] },
      { heading: "Teams", lines: [
        "Everything belongs to a team, and nobody sees what another team has.",
        "A team has projects, a project has environments, and an environment has apps and databases.",
      ] },
      { heading: "Services", lines: [
        "The Tetra Engine builds and runs apps with Docker.",
        "Mailcow handles mail, and Cloudflare handles DNS.",
        "Every feature is a plugin that a platform admin can switch off.",
      ] },
    ],
  },
  {
    slug: "deployment",
    title: "Deployment",
    summary: "Put Tetra Host on a server and keep it up to date.",
    sections: [
      { heading: "Install", lines: [
        "Run `sudo bash scripts/install.sh` on Ubuntu or Debian. Its first lines list every option, such as your domain.",
        "In production, set `APP_SECRET` to a long random value. The panel doesn't start with the default one.",
        "Behind HTTPS, set `SESSION_HTTPS_ONLY=true` and `FORCE_HTTPS_REDIRECT=true`.",
      ] },
      { heading: "Update", lines: [
        "Run `sudo scripts/deploy.sh`. It backs up the database, updates it, and restarts the backend and the console.",
        "If the new console doesn't work, `sudo scripts/deploy.sh --rollback-console` brings the previous one back.",
      ] },
      { heading: "Monitor", lines: [
        "Watch `/api/health` for the console, and `/health` and `/ready` for the backend.",
      ] },
    ],
  },
  {
    slug: "contributing",
    title: "Contributing",
    summary: "What to check before you propose a change.",
    sections: [
      { heading: "Backend", lines: [
        "Keep route handlers short and put the logic in services.",
        "Add a new feature as a plugin of its own.",
        "Run `pytest` and `ruff check .`.",
      ] },
      { heading: "Console", lines: [
        "Every screen comes from a plugin's manifest. `apps/console/README.md` explains how to add one.",
        "Run `pnpm console:check`.",
      ] },
      { heading: "Both", lines: [
        "What the console can do, the `tetra` command line tool can do too, so add the command with the screen.",
      ] },
    ],
  },
]
