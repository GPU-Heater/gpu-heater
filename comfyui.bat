@echo off
setlocal enabledelayedexpansion
title ComfyUI Manager

for /f %%a in ('echo prompt $E ^| cmd') do set "ESC=%%a"
set "RED=%ESC%[91m"
set "GREEN=%ESC%[92m"
set "YELLOW=%ESC%[93m"
set "CYAN=%ESC%[96m"
set "RESET=%ESC%[0m"

set "WORKSPACE=.\ComfyUI"
set "BASE_MODELS_DIR=%WORKSPACE%\models"
set "WORKFLOWS_DEST_DIR=%WORKSPACE%\user\default\workflows"
set "INPUT_DEST_DIR=%WORKSPACE%\input"

if not exist "comfy-env\Scripts\activate.bat" (
    goto :install_phase
) else (
    goto :main_menu
)

:install_phase
echo %CYAN%[Setup]%RESET% Installing requirements...
python -m venv comfy-env
call comfy-env\Scripts\activate.bat
pip install comfy-cli

echo %CYAN%[Setup]%RESET% Downloading ComfyUI (Please select your hardware)...
comfy --workspace "%WORKSPACE%" install

call :copy_files
echo %GREEN%[Setup] Completed! Launching ComfyUI...%RESET%
timeout /t 3 >nul
goto :main_menu

:main_menu
cls
call comfy-env\Scripts\activate.bat
echo %CYAN%========================================%RESET%
echo %CYAN%             COMFYUI MANAGER            %RESET%
echo %CYAN%========================================%RESET%
echo %GREEN%1)%RESET% Run
echo %YELLOW%2)%RESET% Configure (Add/Remove Models)
echo %RED%q)%RESET% Quit
echo %CYAN%========================================%RESET%
set /p main_choice="Enter your choice [1/2/q]: "

if "%main_choice%"=="1" goto :run_comfy
if "%main_choice%"=="2" goto :configure_menu
if /i "%main_choice%"=="q" exit
goto :main_menu

:run_comfy
cls
if not exist "user\logs" mkdir "user\logs"
for /f "usebackq tokens=*" %%I in (`powershell -NoProfile -Command "Get-Date -Format 'yyyyMMdd_HHmmss'"`) do set "DT=%%I"
set "COMFY_LOGFILE=user\logs\comfyui_%DT%.log"

echo %GREEN%Starting ComfyUI...%RESET% %YELLOW%(Press CTRL+C to stop and exit)%RESET%
echo %CYAN%Logs are being written to %COMFY_LOGFILE%%RESET%
powershell -NoProfile -Command "$PSNativeCommandUseErrorActionPreference = $false; comfy --workspace '%WORKSPACE%' launch 2>&1 | ForEach-Object { $_.ToString() } | Tee-Object -FilePath '%COMFY_LOGFILE%'"
exit

:configure_menu
cls
echo %CYAN%========================================%RESET%
echo %CYAN%               CONFIGURE                %RESET%
echo %CYAN%========================================%RESET%
echo %GREEN%1)%RESET% Add New Models
echo %RED%2)%RESET% Delete Existing Models
echo %CYAN%3)%RESET% Verify Workflow Files
echo %YELLOW%b)%RESET% Back to Main Menu
echo %CYAN%========================================%RESET%
set /p conf_choice="Enter your choice [1/2/3/b]: "

if "%conf_choice%"=="1" goto :download_menu
if "%conf_choice%"=="2" goto :delete_menu
if "%conf_choice%"=="3" (
    call :copy_files
    pause
    goto :configure_menu
)
if /i "%conf_choice%"=="b" goto :main_menu
goto :configure_menu

:download_menu
cls
echo %CYAN%=== Download Models ===%RESET%
echo %GREEN%1)%RESET% Video Models (34.9 GB)
echo %GREEN%2)%RESET% Text to Image Models (29.4 GB)
echo %GREEN%3)%RESET% Image to Image / Outpaint Models (32.4 GB)
echo %GREEN%4)%RESET% Audio Models (13.9 GB)
echo %GREEN%5)%RESET% 3D Models (20 GB)
echo %CYAN%0)%RESET% All Models (130.6 GB)
echo %YELLOW%b)%RESET% Back
set /p dl_choice="Enter your choice: "

if "%dl_choice%"=="1" call :dl_video
if "%dl_choice%"=="2" call :dl_text_to_image
if "%dl_choice%"=="3" call :dl_image_to_image_outpaint
if "%dl_choice%"=="4" call :dl_audio
if "%dl_choice%"=="5" call :dl_3d
if "%dl_choice%"=="0" (
    call :dl_video
    call :dl_text_to_image
    call :dl_image_to_image_outpaint
    call :dl_audio
    call :dl_3d
)
if /i "%dl_choice%"=="b" goto :configure_menu

echo %GREEN%Download operation completed.%RESET%
pause
goto :download_menu

:delete_menu
cls
echo %RED%=== Delete Models ===%RESET%
echo %RED%1)%RESET% Delete Video Models
echo %RED%2)%RESET% Delete Text to Image Models
echo %RED%3)%RESET% Delete Image to Image / Outpaint Models
echo %RED%4)%RESET% Delete Audio Models
echo %RED%5)%RESET% Delete 3D Models
echo %RED%0)%RESET% Delete All Models
echo %YELLOW%b)%RESET% Back
set /p del_choice="Enter your choice: "

if "%del_choice%"=="1" call :del_video
if "%del_choice%"=="2" call :del_text_to_image
if "%del_choice%"=="3" call :del_image_to_image_outpaint
if "%del_choice%"=="4" call :del_audio
if "%del_choice%"=="5" call :del_3d
if "%del_choice%"=="0" (
    call :del_video
    call :del_text_to_image
    call :del_image_to_image_outpaint
    call :del_audio
    call :del_3d
    echo %RED%All models deleted.%RESET%
)
if /i "%del_choice%"=="b" goto :configure_menu
pause
goto :delete_menu

:del_video
del /q "%BASE_MODELS_DIR%\text_encoders\gemma_3_12B_it_fp4_mixed.safetensors" 2>nul
del /q "%BASE_MODELS_DIR%\latent_upscale_models\ltx-2-spatial-upscaler-x2-1.0.safetensors" 2>nul
del /q "%BASE_MODELS_DIR%\checkpoints\ltx-2-19b-distilled-fp8.safetensors" 2>nul
echo %RED%Video models deleted.%RESET%
goto :eof

:del_text_to_image
del /q "%BASE_MODELS_DIR%\vae\qwen_image_vae.safetensors" 2>nul
del /q "%BASE_MODELS_DIR%\text_encoders\qwen_2.5_vl_7b_fp8_scaled.safetensors" 2>nul
del /q "%BASE_MODELS_DIR%\diffusion_models\qwen_image_2512_fp8_e4m3fn.safetensors" 2>nul
del /q "%BASE_MODELS_DIR%\loras\Qwen-Image-2512-Lightning-4steps-V1.0-fp32.safetensors" 2>nul
echo %RED%Text to Image models deleted.%RESET%
goto :eof

:del_image_to_image_outpaint
del /q "%BASE_MODELS_DIR%\diffusion_models\flux.1-fill-dev-OneReward-transformer_fp8.safetensors" 2>nul
del /q "%BASE_MODELS_DIR%\diffusion_models\flux1-dev-kontext_fp8_scaled.safetensors" 2>nul
del /q "%BASE_MODELS_DIR%\text_encoders\clip_l.safetensors" 2>nul
del /q "%BASE_MODELS_DIR%\vae\ae.safetensors" 2>nul
del /q "%BASE_MODELS_DIR%\text_encoders\t5xxl_fp16.safetensors" 2>nul
echo %RED%Image to Image / Outpaint models deleted.%RESET%
goto :eof

:del_audio
del /q "%BASE_MODELS_DIR%\text_encoders\t5gemma_b_b_ul2.safetensors" 2>nul
del /q "%BASE_MODELS_DIR%\text_encoders\qwen3.5_2b_bf16.safetensors" 2>nul
del /q "%BASE_MODELS_DIR%\checkpoints\stable_audio_3_medium.safetensors" 2>nul
echo %RED%Audio models deleted.%RESET%
goto :eof

:del_3d
del /q "%BASE_MODELS_DIR%\checkpoints\hunyuan_3d_v2.1.safetensors" 2>nul
del /q "%BASE_MODELS_DIR%\diffusion_models\flux-2-klein-base-9b_int8_convrot.safetensors" 2>nul
del /q "%BASE_MODELS_DIR%\loras\flux-2-klein-9b_distill_lora_avg_rank_345_bf16.safetensors" 2>nul
del /q "%BASE_MODELS_DIR%\loras\ultratex_flux2_klein_9b_albedo_lora_bf16.safetensors" 2>nul
del /q "%BASE_MODELS_DIR%\loras\ultratex_flux2_klein_9b_metallic_roughness_lora_bf16.safetensors" 2>nul
del /q "%BASE_MODELS_DIR%\embeddings\flux-2-klein-9b_empty_prompt.safetensors" 2>nul
del /q "%BASE_MODELS_DIR%\vae\ultratex_flux2_vae_fp32.safetensors" 2>nul
del /q "%BASE_MODELS_DIR%\background_removal\birefnet.safetensors" 2>nul
echo %RED%3D models deleted.%RESET%
goto :eof

:copy_files
echo %CYAN%^>^> Copying asset files...%RESET%
if not exist "%WORKFLOWS_DEST_DIR%" mkdir "%WORKFLOWS_DEST_DIR%"
if not exist "%INPUT_DEST_DIR%" mkdir "%INPUT_DEST_DIR%"

set "workflow_files=image_to_3d.json image_to_image.json image_to_video.json outpaint.json text_to_audio.json text_to_image.json text_to_video.json"

for %%F in (%workflow_files%) do (
    if exist "workflows-raw\%%F" (
        copy "workflows-raw\%%F" "%WORKFLOWS_DEST_DIR%\" >nul
        echo %GREEN%Copied %%F -^> %WORKFLOWS_DEST_DIR%\%RESET%
    )
)
if exist "workflows-raw\gpu-heater.png" (
    copy "workflows-raw\gpu-heater.png" "%INPUT_DEST_DIR%\" >nul
    echo %GREEN%Copied gpu-heater.png -^> %INPUT_DEST_DIR%\%RESET%
)
goto :eof

:download
set "URL=%~1"
set "FOLDER=%~2"
set "FILENAME=%~3"
set "DEST=%BASE_MODELS_DIR%\%FOLDER%"
if not exist "%DEST%" mkdir "%DEST%"
echo %CYAN%^>^> Downloading: %FILENAME% -^> %DEST%%RESET%
curl -L -C - -o "%DEST%\%FILENAME%" "%URL%"
goto :eof

:dl_3d
echo %CYAN%=== Downloading 3D Models (20 GB) ===%RESET%
call :download "https://huggingface.co/Comfy-Org/hunyuan3D_2.1_repackaged/resolve/main/hunyuan_3d_v2.1.safetensors" "checkpoints" "hunyuan_3d_v2.1.safetensors"
call :download "https://huggingface.co/Comfy-Org/UltraTex/resolve/main/diffusion_models/flux-2-klein-base-9b_int8_convrot.safetensors" "diffusion_models" "flux-2-klein-base-9b_int8_convrot.safetensors"
call :download "https://huggingface.co/Comfy-Org/UltraTex/resolve/main/loras/flux-2-klein-9b_distill_lora_avg_rank_345_bf16.safetensors" "loras" "flux-2-klein-9b_distill_lora_avg_rank_345_bf16.safetensors"
call :download "https://huggingface.co/Comfy-Org/UltraTex/resolve/main/loras/ultratex_flux2_klein_9b_albedo_lora_bf16.safetensors" "loras" "ultratex_flux2_klein_9b_albedo_lora_bf16.safetensors"
call :download "https://huggingface.co/Comfy-Org/UltraTex/resolve/main/loras/ultratex_flux2_klein_9b_metallic_roughness_lora_bf16.safetensors" "loras" "ultratex_flux2_klein_9b_metallic_roughness_lora_bf16.safetensors"
call :download "https://huggingface.co/Comfy-Org/UltraTex/resolve/main/embeddings/flux-2-klein-9b_empty_prompt.safetensors" "embeddings" "flux-2-klein-9b_empty_prompt.safetensors"
call :download "https://huggingface.co/Comfy-Org/UltraTex/resolve/main/vae/ultratex_flux2_vae_fp32.safetensors" "vae" "ultratex_flux2_vae_fp32.safetensors"
call :download "https://huggingface.co/Comfy-Org/BiRefNet/resolve/main/background_removal/birefnet.safetensors" "background_removal" "birefnet.safetensors"
goto :eof

:dl_audio
echo %CYAN%=== Downloading Audio Models (13.9 GB) ===%RESET%
call :download "https://huggingface.co/Comfy-Org/stable-audio-3/resolve/main/text_encoders/t5gemma_b_b_ul2.safetensors" "text_encoders" "t5gemma_b_b_ul2.safetensors"
call :download "https://huggingface.co/Comfy-Org/Qwen3.5/resolve/main/text_encoders/qwen3.5_2b_bf16.safetensors" "text_encoders" "qwen3.5_2b_bf16.safetensors"
call :download "https://huggingface.co/Comfy-Org/stable-audio-3/resolve/main/checkpoints/stable_audio_3_medium.safetensors" "checkpoints" "stable_audio_3_medium.safetensors"
goto :eof

:dl_text_to_image
echo %CYAN%=== Downloading Text to Image Models (29.4 GB) ===%RESET%
call :download "https://huggingface.co/Comfy-Org/Qwen-Image_ComfyUI/resolve/main/split_files/vae/qwen_image_vae.safetensors" "vae" "qwen_image_vae.safetensors"
call :download "https://huggingface.co/Comfy-Org/Qwen-Image_ComfyUI/resolve/main/split_files/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors" "text_encoders" "qwen_2.5_vl_7b_fp8_scaled.safetensors"
call :download "https://huggingface.co/Comfy-Org/Qwen-Image_ComfyUI/resolve/main/split_files/diffusion_models/qwen_image_2512_fp8_e4m3fn.safetensors" "diffusion_models" "qwen_image_2512_fp8_e4m3fn.safetensors"
call :download "https://huggingface.co/lightx2v/Qwen-Image-2512-Lightning/resolve/main/Qwen-Image-2512-Lightning-4steps-V1.0-fp32.safetensors" "loras" "Qwen-Image-2512-Lightning-4steps-V1.0-fp32.safetensors"
goto :eof

:dl_image_to_image_outpaint
echo %CYAN%=== Downloading Image to Image / Outpaint Models (32.4 GB) ===%RESET%
call :download "https://huggingface.co/Comfy-Org/OneReward_repackaged/resolve/main/split_files/diffusion_models/flux.1-fill-dev-OneReward-transformer_fp8.safetensors" "diffusion_models" "flux.1-fill-dev-OneReward-transformer_fp8.safetensors"
call :download "https://huggingface.co/Comfy-Org/flux1-kontext-dev_ComfyUI/resolve/main/split_files/diffusion_models/flux1-dev-kontext_fp8_scaled.safetensors" "diffusion_models" "flux1-dev-kontext_fp8_scaled.safetensors"
call :download "https://huggingface.co/comfyanonymous/flux_text_encoders/resolve/main/clip_l.safetensors" "text_encoders" "clip_l.safetensors"
call :download "https://huggingface.co/Comfy-Org/Lumina_Image_2.0_Repackaged/resolve/main/split_files/vae/ae.safetensors" "vae" "ae.safetensors"
call :download "https://huggingface.co/comfyanonymous/flux_text_encoders/resolve/main/t5xxl_fp16.safetensors" "text_encoders" "t5xxl_fp16.safetensors"
goto :eof

:dl_video
echo %CYAN%=== Downloading Video Models (34.9 GB) ===%RESET%
call :download "https://huggingface.co/Comfy-Org/ltx-2/resolve/main/split_files/text_encoders/gemma_3_12B_it_fp4_mixed.safetensors" "text_encoders" "gemma_3_12B_it_fp4_mixed.safetensors"
call :download "https://huggingface.co/Lightricks/LTX-2/resolve/main/ltx-2-spatial-upscaler-x2-1.0.safetensors" "latent_upscale_models" "ltx-2-spatial-upscaler-x2-1.0.safetensors"
call :download "https://huggingface.co/Lightricks/LTX-2/resolve/main/ltx-2-19b-distilled-fp8.safetensors" "checkpoints" "ltx-2-19b-distilled-fp8.safetensors"
goto :eof