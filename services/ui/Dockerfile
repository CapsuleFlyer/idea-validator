FROM nginxinc/nginx-unprivileged:1.27-alpine
# Pull in the security fixes the base image is missing (the CI scan fails the build on CRITICAL issues that have a fix).
USER root
RUN apk upgrade --no-cache
USER 101
COPY services/ui/nginx.conf /etc/nginx/conf.d/default.conf
COPY services/ui/index.html services/ui/config.js /usr/share/nginx/html/
EXPOSE 8080
