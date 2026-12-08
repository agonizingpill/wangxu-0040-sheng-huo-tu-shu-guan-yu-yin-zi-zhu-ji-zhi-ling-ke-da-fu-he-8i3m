# Local (non-Docker) test environment for the wangxu-0040 backend.
export DATABASE_URL="postgresql://wangxu@127.0.0.1:18119/wangxu"
export REDIS_URL="redis://127.0.0.1:16379/0"
export JWT_SECRET="local-demo-change-this-jwt-key-at-deployment"
export PROJECT_ID="wangxu-0040"
export SEED_DEMO="false"
export PATH="/tmp/pgroot/usr/lib/postgresql/15/bin:/tmp/redisroot/usr/bin:$PATH"
export PYTHONPATH="/workspace/backend"
