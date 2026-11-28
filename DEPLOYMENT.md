# Deploying to the cloud

The app is one Docker container listening on `$PORT` (default 8000) with a `/health` endpoint, so
it runs on any container platform. Pick **one** option below.

> Note on data: SQLite lives inside the container. On Render free / Cloud Run / Fly (without a
> volume) the data is wiped when the container restarts - the app simply re-creates the demo data
> and re-trains the models on startup, which is fine for a demo. For permanent storage on a
> platform, attach a persistent disk/volume mounted at `/data`, or on EC2 use the Docker volume
> (already in the script).

---
## Option A - Render (easiest, free tier, no CLI)
1. Create a GitHub repository and push this folder to it
   (`git init && git add . && git commit -m "pollution dashboard" && git remote add origin <url> && git push -u origin main`).
2. Sign up at https://render.com and connect GitHub.
3. **New > Blueprint** > select the repository. Render reads `render.yaml` and builds the Dockerfile.
4. After ~5 minutes you get a public URL like `https://smart-pollution-dashboard.onrender.com`.
   (Free services sleep after inactivity; the first request after a pause is slow.)

## Option B - Google Cloud Run
1. Install the gcloud CLI and run `gcloud auth login`. Create a GCP project with billing enabled.
2. From this folder:
   ```bash
   ./deploy/gcp-cloud-run.sh YOUR_PROJECT_ID asia-south1
   ```
3. The script prints the service URL. `--max-instances 1` keeps cost low and keeps the in-memory
   models consistent.

## Option C - Fly.io
```bash
fly auth login
fly launch --copy-config --no-deploy     # pick a unique app name when asked
fly deploy
fly open
```
(Optional persistence: `fly volumes create pollution_data --size 1 --region bom` and add
`[mounts] source="pollution_data" destination="/data"` to fly.toml.)

## Option D - AWS EC2 (classic "cloud computing" lab style)
1. Push the project to GitHub (or copy it to the instance with `scp`).
2. EC2 > Launch instance: Ubuntu 24.04, `t3.small`, security group allowing inbound **TCP 80** (and 22 for SSH).
3. Under *Advanced > User data*, paste `deploy/aws-ec2-user-data.sh` after editing `REPO_URL`.
4. Open `http://<instance-public-ip>` after a few minutes.
Data persists in the `pollution_data` Docker volume.

---
## Check it works after deploying
```bash
curl https://YOUR-URL/health
curl "https://YOUR-URL/api/ml/forecast?location=Highway&hours=6"
curl https://YOUR-URL/api/ml/models
```
