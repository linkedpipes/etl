# HTTP server for static files.
# Mount the files to serve to /usr/share/nginx/html.
FROM nginx:1.31.11
EXPOSE 80
HEALTHCHECK --interval=1s --timeout=5s --retries=60 CMD curl -s -o /dev/null http://127.0.0.1/
