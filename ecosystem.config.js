// PM2 Ecosystem Config for MyOperator Monitor
// Usage: pm2 start ecosystem.config.js
// Docs:  https://pm2.keymetrics.io/docs/usage/application-declaration/

module.exports = {
  apps: [
    {
      name: "myoperator-monitor",
      script: "monitor.py",
      interpreter: "python",        // Or full path: "C:/Users/.../python.exe"

      // Restart policy
      autorestart: true,            // Auto-restart on crash
      watch: false,                 // Don't restart on file changes (set true for dev)
      max_restarts: 10,             // Max restarts before PM2 gives up
      min_uptime: "10s",            // Minimum uptime to count as a successful start
      restart_delay: 5000,          // ms to wait before restart

      // Memory guard (restart if over 300 MB — prevents leaks)
      max_memory_restart: "300M",

      // Logging
      output: "logs/pm2_out.log",   // stdout log
      error: "logs/pm2_err.log",    // stderr log
      log_date_format: "YYYY-MM-DD HH:mm:ss",
      merge_logs: true,

      // Environment
      env: {
        NODE_ENV: "production",
        PYTHONUNBUFFERED: "1",       // Ensure Python stdout isn't buffered
      },
    },
  ],
};
