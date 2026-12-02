FROM nginxinc/nginx-unprivileged:1.27-alpine
COPY services/ui/nginx.conf /etc/nginx/conf.d/default.conf
COPY services/ui/index.html services/ui/config.js /usr/share/nginx/html/
EXPOSE 8080
