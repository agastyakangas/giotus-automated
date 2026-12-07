# Dockerfile for Trading Bot
FROM python:3.11-slim

WORKDIR /app

# Set timezone to Asia/Kolkata
ENV TZ=Asia/Kolkata
RUN ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone

# Install system dependencies & cron
RUN apt-get update && apt-get install -y --no-install-recommends \
    cron \
    tzdata \
    && rm -rf /var/lib/apt/lists/*

# Install python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt requests

# Copy application source
COPY crypto_bot/ ./crypto_bot/
COPY run_bot.sh .
RUN chmod +x run_bot.sh

# Setup cron job to run every day at 8:45 PM IST
RUN echo "45 20 * * * /app/run_bot.sh >> /var/log/cron.log 2>&1" > /etc/cron.d/trading-bot-cron && \
    chmod 0644 /etc/cron.d/trading-bot-cron && \
    crontab /etc/cron.d/trading-bot-cron

# Create log file
RUN touch /var/log/cron.log

# Start cron daemon in foreground
CMD ["cron", "-f"]
