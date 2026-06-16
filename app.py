import os
import zipfile
import uuid
import time
import threading
from flask import Flask, request, render_template, send_file
from werkzeug.utils import secure_filename
from moviepy import VideoFileClip

app = Flask(__name__)

UPLOAD_FOLDER = 'temp_processing'
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# --- NEW: Background Cleanup Worker ---
def cleanup_old_files():
    """Runs continuously in the background to delete files older than 1 hour."""
    while True:
        try:
            now = time.time()
            for filename in os.listdir(UPLOAD_FOLDER):
                file_path = os.path.join(UPLOAD_FOLDER, filename)
                
                if os.path.isfile(file_path):
                    # Get the exact time the file was created/modified
                    file_mtime = os.path.getmtime(file_path)
                    
                    # 3600 seconds = 1 hour. If it's older than that, trash it.
                    if now - file_mtime > 3600:
                        os.remove(file_path)
                        print(f"Background Cleanup: Deleted old file '{filename}'")
        except Exception as e:
            print(f"Cleanup error: {e}")
        
        # Go to sleep for 30 minutes (1800 seconds) before checking again
        time.sleep(1800)

# Start the background worker immediately before the app even receives traffic
cleanup_thread = threading.Thread(target=cleanup_old_files, daemon=True)
cleanup_thread.start()


# Helper function to convert "MM:SS" into plain seconds
def parse_time(time_str):
    if not time_str:
        return None
    parts = time_str.split(':')
    if len(parts) == 2:
        return int(parts[0]) * 60 + int(parts[1])
    return int(parts[0])

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/extract', methods=['POST'])
def extract():
    files = request.files.getlist('video_file')
    if not files or files[0].filename == '':
        return "No selected file", 400

    audio_format = request.form.get('format', 'mp3')
    bitrate = request.form.get('bitrate', '192k')
    start_time = parse_time(request.form.get('start_time'))
    end_time = parse_time(request.form.get('end_time'))

    output_files = []

    for file in files:
        if file.filename:
            # --- NEW: Unique Filenames ---
            original_filename = secure_filename(file.filename)
            unique_id = uuid.uuid4().hex  # Generates the random string
            
            # Save it to the server as "uniqueID_filename.mp4"
            server_filename = f"{unique_id}_{original_filename}"
            video_path = os.path.join(UPLOAD_FOLDER, server_filename)
            file.save(video_path)

            # Setup the output paths
            base_name, _ = os.path.splitext(original_filename)
            audio_server_filename = f"{unique_id}_{base_name}.{audio_format}"
            audio_path = os.path.join(UPLOAD_FOLDER, audio_server_filename)
            
            # This is the clean name the user will actually see when they download it
            clean_download_name = f"{base_name}.{audio_format}"

            try:
                video_clip = VideoFileClip(video_path)
                
                if start_time is not None or end_time is not None:
                    t_start = start_time if start_time is not None else 0
                    t_end = end_time if end_time is not None else video_clip.duration
                    
                    if hasattr(video_clip, 'subclipped'):
                        video_clip = video_clip.subclipped(t_start, t_end)
                    else:
                        video_clip = video_clip.subclip(t_start, t_end)

                if video_clip.audio is not None:
                    write_kwargs = {}
                    if audio_format in ['mp3', 'ogg']:
                        write_kwargs['bitrate'] = bitrate
                        
                    video_clip.audio.write_audiofile(audio_path, **write_kwargs)
                    
                    # Save both the messy server path and the clean user name
                    output_files.append((audio_path, clean_download_name))
                
                video_clip.close()
            except Exception as e:
                print(f"Error processing {original_filename}: {e}")
            finally:
                # Delete the heavy video file immediately
                if os.path.exists(video_path):
                    os.remove(video_path)

    if not output_files:
        return "Error: Could not extract audio. Ensure videos have audio tracks.", 400

    # Return logic: Single file vs ZIP file
    if len(output_files) == 1:
        actual_path, clean_name = output_files[0]
        # Download_name forces the browser to ignore the UUID and use the clean name
        return send_file(actual_path, as_attachment=True, download_name=clean_name)
    else:
        # Give the zip file a UUID so it doesn't clash with other zips
        zip_server_name = f"{uuid.uuid4().hex}_extracted_audio.zip"
        zip_path = os.path.join(UPLOAD_FOLDER, zip_server_name)
        
        with zipfile.ZipFile(zip_path, 'w') as zipf:
            for actual_path, clean_name in output_files:
                # Write it into the zip folder using the clean name
                zipf.write(actual_path, clean_name)
                os.remove(actual_path)

        return send_file(zip_path, as_attachment=True, download_name="extracted_audio.zip")

if __name__ == '__main__':
    app.run(debug=True)