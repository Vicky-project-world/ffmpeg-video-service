# FFmpeg Video Generator Service

Flask service for generating videos from images, video clips, and audio using FFmpeg.

## Features
- Download media from Google Drive
- Process images and videos with FFmpeg
- Combine scenes with audio
- Upload final video to Google Drive

## Environment Variables Required
```bash
GOOGLE_CLIENT_ID=your_client_id
GOOGLE_CLIENT_SECRET=your_client_secret
GOOGLE_REFRESH_TOKEN=your_refresh_token
GOOGLE_DRIVE_FOLDER_ID=your_folder_id
PORT=5000