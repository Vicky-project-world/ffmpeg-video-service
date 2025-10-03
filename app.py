from flask import Flask, request, jsonify
import os
import subprocess
import json
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload, MediaFileUpload
import tempfile
import shutil
import logging

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)

def get_drive_service():
    """Initialize Google Drive API service"""
    try:
        creds_info = {
            'client_id': os.environ.get('GOOGLE_CLIENT_ID'),
            'client_secret': os.environ.get('GOOGLE_CLIENT_SECRET'),
            'refresh_token': os.environ.get('GOOGLE_REFRESH_TOKEN'),
            'token_uri': 'https://oauth2.googleapis.com/token'
        }
        creds = Credentials.from_authorized_user_info(creds_info)
        return build('drive', 'v3', credentials=creds)
    except Exception as e:
        logger.error(f"Error initializing Drive service: {str(e)}")
        raise

def download_from_drive(file_id, destination):
    """Download file from Google Drive"""
    try:
        service = get_drive_service()
        request = service.files().get_media(fileId=file_id)
        
        with open(destination, 'wb') as fh:
            downloader = MediaIoBaseDownload(fh, request)
            done = False
            while not done:
                status, done = downloader.next_chunk()
                if status:
                    logger.info(f"Download {int(status.progress() * 100)}%")
        logger.info(f"Downloaded file {file_id} to {destination}")
        return True
    except Exception as e:
        logger.error(f"Error downloading from Drive: {str(e)}")
        return False

def upload_to_drive(file_path, folder_id, filename):
    """Upload file to Google Drive"""
    try:
        service = get_drive_service()
        
        file_metadata = {
            'name': filename,
            'parents': [folder_id]
        }
        
        media = MediaFileUpload(file_path, resumable=True)
        file = service.files().create(
            body=file_metadata,
            media_body=media,
            fields='id,name'
        ).execute()
        
        logger.info(f"Uploaded {filename} to Drive: {file.get('id')}")
        return file.get('id')
    except Exception as e:
        logger.error(f"Error uploading to Drive: {str(e)}")
        return None

def create_video_from_scenes(scenes, audio_path, output_path, video_type):
    """Create video using FFmpeg with scenes and audio"""
    temp_dir = tempfile.mkdtemp(dir='/tmp/video_processing')
    logger.info(f"Created temp directory: {temp_dir}")
    
    try:
        # Download all media files
        scene_files = []
        for i, scene in enumerate(scenes):
            file_ext = 'mp4' if scene['mediaType'] == 'video' else 'jpg'
            local_file = os.path.join(temp_dir, f"scene_{i}.{file_ext}")
            
            logger.info(f"Downloading scene {i} from Drive: {scene['driveFileId']}")
            if not download_from_drive(scene['driveFileId'], local_file):
                raise Exception(f"Failed to download scene {i}")
            
            scene_files.append({
                'path': local_file,
                'duration': scene['duration'],
                'type': scene['mediaType']
            })
        
        # Process each scene
        processed_scenes = []
        
        for i, scene_file in enumerate(scene_files):
            output_file = os.path.join(temp_dir, f"processed_{i}.mp4")
            
            if scene_file['type'] == 'image':
                # Convert image to video with duration
                logger.info(f"Converting image {i} to video")
                cmd = [
                    'ffmpeg', '-y', '-loop', '1', '-i', scene_file['path'],
                    '-c:v', 'libx264', '-t', str(scene_file['duration']),
                    '-pix_fmt', 'yuv420p', '-r', '30',
                    '-vf', 'scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black',
                    output_file
                ]
            else:
                # Process video
                logger.info(f"Processing video {i}")
                cmd = [
                    'ffmpeg', '-y', '-i', scene_file['path'],
                    '-t', str(scene_file['duration']),
                    '-c:v', 'libx264', '-preset', 'fast',
                    '-vf', 'scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black',
                    '-r', '30',
                    output_file
                ]
            
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode != 0:
                logger.error(f"FFmpeg error for scene {i}: {result.stderr}")
                raise Exception(f"FFmpeg failed for scene {i}")
            
            processed_scenes.append(output_file)
        
        # Create concat file
        concat_file = os.path.join(temp_dir, 'concat.txt')
        with open(concat_file, 'w') as f:
            for scene in processed_scenes:
                f.write(f"file '{scene}'\n")
        
        # Concatenate all scenes
        temp_video = os.path.join(temp_dir, 'temp_video.mp4')
        logger.info("Concatenating all scenes")
        cmd = [
            'ffmpeg', '-y', '-f', 'concat', '-safe', '0',
            '-i', concat_file,
            '-c', 'copy', temp_video
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            logger.error(f"Concatenation error: {result.stderr}")
            raise Exception("Failed to concatenate scenes")
        
        # Add audio to video
        logger.info("Adding audio to video")
        cmd = [
            'ffmpeg', '-y', '-i', temp_video, '-i', audio_path,
            '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k',
            '-map', '0:v:0', '-map', '1:a:0',
            '-shortest', output_path
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            logger.error(f"Audio merge error: {result.stderr}")
            raise Exception("Failed to add audio")
        
        logger.info(f"Video created successfully: {output_path}")
        return True
        
    except Exception as e:
        logger.error(f"Error creating video: {str(e)}")
        return False
    finally:
        # Cleanup temp directory
        try:
            shutil.rmtree(temp_dir, ignore_errors=True)
            logger.info(f"Cleaned up temp directory: {temp_dir}")
        except:
            pass

@app.route('/health', methods=['GET'])
def health():
    """Health check endpoint"""
    return jsonify({'status': 'healthy', 'service': 'ffmpeg-video-generator'}), 200

@app.route('/generate-video', methods=['POST'])
def generate_video():
    """
    Main endpoint to generate video
    Expects JSON with:
    - audioFileId: Google Drive file ID of audio
    - scenes: Array of scene objects with driveFileId, duration, mediaType
    - title: Video title
    - videoType: 'short' or 'long'
    """
    try:
        data = request.json
        audio_file_id = data.get('audioFileId')
        scenes_str = data.get('scenes', '[]')
        
        # Parse scenes if it's a string
        if isinstance(scenes_str, str):
            scenes = json.loads(scenes_str)
        else:
            scenes = scenes_str
            
        title = data.get('title', 'video')
        video_type = data.get('videoType', 'short')
        
        logger.info(f"Received request: title={title}, type={video_type}, scenes={len(scenes)}")
        
        if not audio_file_id or not scenes:
            return jsonify({'error': 'Missing required parameters'}), 400
        
        # Create temp directory for processing
        temp_dir = tempfile.mkdtemp(dir='/tmp/video_processing')
        
        try:
            # Download audio file
            audio_path = os.path.join(temp_dir, 'audio.mp3')
            logger.info(f"Downloading audio file: {audio_file_id}")
            if not download_from_drive(audio_file_id, audio_path):
                return jsonify({'error': 'Failed to download audio'}), 500
            
            # Generate output video
            output_path = os.path.join(temp_dir, 'output.mp4')
            logger.info(f"Creating video with {len(scenes)} scenes")
            
            success = create_video_from_scenes(scenes, audio_path, output_path, video_type)
            
            if not success:
                return jsonify({'error': 'Failed to create video'}), 500
            
            # Upload to Google Drive
            folder_id = os.environ.get('GOOGLE_DRIVE_FOLDER_ID')
            safe_title = "".join(c for c in title if c.isalnum() or c in (' ', '-', '_')).rstrip()
            filename = f"{safe_title}_{video_type}.mp4"
            
            logger.info(f"Uploading video to Drive: {filename}")
            video_file_id = upload_to_drive(output_path, folder_id, filename)
            
            if not video_file_id:
                return jsonify({'error': 'Failed to upload video'}), 500
            
            return jsonify({
                'success': True,
                'videoFileId': video_file_id,
                'filename': filename
            }), 200
            
        finally:
            # Cleanup
            try:
                shutil.rmtree(temp_dir, ignore_errors=True)
            except:
                pass
            
    except Exception as e:
        logger.error(f"Error in generate_video: {str(e)}")
        return jsonify({'error': str(e)}), 500

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)