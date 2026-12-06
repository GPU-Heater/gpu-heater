# GPU-Heater: Your Private, All-in-One Local AI Workspace

Turn your idle VRAM into a productivity powerhouse—and maybe generate a little room heat in the process. GPU-Heater is a privacy-first, multimodal AI platform that unifies text, code generation, vision analysis, video synthesis, audio, and 3D modeling into a single intuitive interface. Built on local execution engines like **Ollama** and **ComfyUI**, it provides an end-to-end AI hub that runs entirely on your local machine, keeping your data strictly on-premise.

> ⚠️ **Development Notice:**  
> **GPU-Heater is currently in active development (Alpha v0.1.0).**  
> We have primarily verified this build on Windows and macOS. Hardware behaviors can vary across different setups—feel free to **[open an Issue](../../issues)** for hardware compatibility reports, log submissions, and bug feedback!

---

### ⚠️ Hardware Expectations & System Optimization

* **A Personal Sandbox:** GPU-Heater is engineered specifically for homelabs and single-user environments, not concurrent enterprise queues. To protect consumer-grade GPUs from Out-of-Memory (OOM) errors, the architecture employs a strict global hardware lock. When you trigger heavy visual or audio workflows, large language models are actively unloaded from VRAM and restored automatically when execution completes.
* **The "Heater" Reality & Performance:** Running high-parameter models (such as 32B architectures) on consumer hardware (e.g., a 12GB RTX 4070) requires intensive RAM/VRAM offloading. Expect generation times of 1 to 5 minutes for deep reasoning chains or complex architectural scaffolding. *Disclaimer:* Heavy local computation generates substantial thermal output; adequate hardware cooling is the responsibility of the user.
* **💡 Recommended: Virtual Memory / Pagefile Optimization:** When running large models with high context windows, system RAM and VRAM can saturate rapidly. To prevent crashes, process terminations, or hard OOM exceptions:
  * **Windows:** Ensure your **Virtual Memory (Pagefile)** is enabled on a fast NVMe SSD and set to at least **32 GB – 64 GB** (or set to "System managed" across drives with ample free space).
  * **Linux:** Configure a dedicated **Swap file/partition** of at least **32 GB** with swappiness configured appropriately.

---

### ✨ Core Capabilities

**Brain & Logic Orchestration**
* **Single Main Model:** The selected default Ollama model handles chat, helper operations, prompt enhancement, and automatically generated conversation titles. Separate title or helper models are not required.
* **Coding Extension:** Coding tools remain available through the coder extension and use the same selected main model; there is no separate Coder Mode in the chat interface.
* **Automated Prompt Enhancement:** An integrated engineering layer parses user intent and structures it into optimized JSON configurations tailored for headless ComfyUI pipelines.

**Multimodal Studio**
* **Controlled Generation:** Workflows are never triggered blindly. Configure exact aspect ratios, padding, and seeds before executing Text-to-Image, Image-to-Image, Image-to-Video, Outpainting, audio effects, or 3D Modeling pipelines.
* **Audio & Vision Stack:** Transcribe media using `faster-whisper`, classify acoustic events with AudioSet models, and synthesize localized speech via `Chatterbox Multilingual TTS` voice cloning.

**Knowledge Integration (RAG & Web)**
* **Local Document RAG:** Parses `.pdf`, `.docx`, `.pptx`, multi-sheet `.xlsx`, and source repositories. Documents are vectorized with `nomic-embed-text` and indexed in a local ChromaDB for context-aware retrieval.
* **Live Web & RSS Intelligence:** Dynamically fetches real-time data via DuckDuckGo, scrapes web pages using Trafilatura and BeautifulSoup, and continuously parses custom RSS/Atom feeds to augment offline knowledge.
* **Independent User Profiles:** Every profile, including Default, stores its system prompt, personal context, model settings, chat database, uploads, generated files, voice files, and knowledge base under `user/profiles/<profile-id>/`. The first launch migrates legacy root-level `user/` data into `user/profiles/default/` without overwriting collisions; conflicting legacy files are preserved in `legacy_root_backup/`.
* **Persistent AI Options:** RAG, Archive Search, web search, personal context, auto-learning, unlimited output, and prompt-enhancement preferences are saved independently for each profile and restored at the next session. Enabled context options are also applied to local Ollama helper tasks.
* **Optional Archive Search:** Enable Archive Search in Model Parameters and configure a compatible ZIM Reader server URL in Settings. The integration checks `/api/languages` and sends the detected language with the prompt to `/api/agent-search`.
* **Unicode PDF Export:** PDF output uses an installed TrueType font with broad Unicode coverage when available. Set `PDF_UNICODE_FONT` to choose a specific `.ttf` font on systems where automatic font discovery is insufficient.

**Developer Ecosystem**
* **Coding Extension:** Keeps IDE-oriented completion, error analysis, project inspection, and workspace-generation endpoints available through the coder extension. These tools use the configured main Ollama model and do not add a separate Coder Mode to the chat interface.

**Privacy & Interface**
* **Zero External Data Leakage:** Operates exclusively over local loopback endpoints (`127.0.0.1`), ensuring all repositories, audio samples, and documents remain private.
* **Customizable UI:** Features Modern, Glass, and 3D Retro themes powered by a hardware-accelerated Canvas engine, with native localization support for over 30 languages.

---

# 🚀 Setup & Installation

### Quick Start (Automated Bootstrap)

The included initialization scripts inspect your system, set up clean virtual environments, install dependencies, and automatically download core prerequisites (Python, Git, and Ollama) if they are missing.

#### 1. Start the Main Workspace Backend

* **Windows:**
```cmd
.\start.bat

```

* **Linux / macOS:**

```bash
chmod +x start.sh
./start.sh

```

The setup will prompt you to select your target compute device (NVIDIA CUDA 12.4 or CPU) and pre-cache core audio/whisper models. Once initialized, the main web server will run at `http://127.0.0.1:2004`.

#### 2. Start the Multimodal Engine (ComfyUI)

Open a separate terminal window and execute:

* **Windows:**

```cmd
.\comfyui.bat

```

* **Linux / macOS:**

```bash
chmod +x comfyui.sh
./comfyui.sh

```

This launches an interactive CLI manager that configures the isolated environment, automatically provisions workflow templates, and exposes the ComfyUI API backend at `http://127.0.0.1:8188`.

#### 3. Recommended Ollama Models

Pull the suggested main model and the local embedding model:

```bash
# Default profile
ollama pull qwen3.8:27b

# Local RAG vector embeddings
ollama pull nomic-embed-text

```

---

## 🎨 Multimodal Models & Storage

GPU-Heater utilizes headless, pre-configured ComfyUI pipelines. You do **not** need to manually connect node graphs; execution is handled directly from the chat interface.

### ⚡ Automated Model Management (Recommended)

You do not have to download models manually. The `comfyui.bat` (Windows) and `comfyui.sh` (Linux/macOS) utilities provide a built-in download and cleanup manager with full resume support:

1. Run `comfyui.bat` or `./comfyui.sh`.
2. Choose **`2) Configure (Add/Remove Models)`**.
3. Select **`1) Add New Models`** to download individual pipelines or pull all models at once.
4. To reclaim disk space, select **`2) Delete Existing Models`** at any time.

```text
=== Download Models ===
1) Video Models (34.9 GB)
2) Text to Image Models (29.4 GB)
3) Image to Image / Outpaint Models (32.4 GB)
4) Audio Models (13.9 GB)
5) 3D Models (20 GB)
0) All Models (130.6 GB)

```

---

### 📦 Storage Footprint & Manual Reference

#### Storage Summary

| Pipeline Group | Storage Footprint | Primary Capability |
| --- | --- | --- |
| **Base Environment** | ~14.9 GB | Workspace code, venvs, ComfyUI core, and Whisper stack |
| **Video** | 34.9 GB | LTX-2 Distilled Text-to-Video / Image-to-Video + Spatial Upscaler |
| **Text to Image** | 29.4 GB | Qwen-Image-2512 + Lightning 4-Steps LoRA |
| **Image to Image / Outpaint** | 32.4 GB | FLUX.1 Kontext Dev + FLUX.1 Fill Dev OneReward |
| **Audio** | 13.9 GB | Stable Audio 3 Medium + Qwen 3.5 2B & T5Gemma Encoders |
| **3D** | 20.0 GB | Hunyuan3D v2.1 + UltraTex FLUX.2 Klein 9B PBR & BiRefNet |
| **Total Multimodal Suite** | **~145.5 GB** | Full offline generation capability (130.6 GB models + ~14.9 GB base) |

#### Model Files & Directory Placements

If you prefer to download assets manually, place each `.safetensors` file into its respective folder under `ComfyUI/models/`:

| Workflow | Direct Download URL | Target Directory (`ComfyUI/models/`) |
| --- | --- | --- |
| **3D** | [hunyuan_3d_v2.1.safetensors](https://huggingface.co/Comfy-Org/hunyuan3D_2.1_repackaged/resolve/main/hunyuan_3d_v2.1.safetensors) | `checkpoints/` |
| **3D** | [flux-2-klein-base-9b_int8_convrot.safetensors](https://huggingface.co/Comfy-Org/UltraTex/resolve/main/diffusion_models/flux-2-klein-base-9b_int8_convrot.safetensors) | `diffusion_models/` |
| **3D** | [flux-2-klein-9b_distill_lora_avg_rank_345_bf16.safetensors](https://huggingface.co/Comfy-Org/UltraTex/resolve/main/loras/flux-2-klein-9b_distill_lora_avg_rank_345_bf16.safetensors) | `loras/` |
| **3D** | [ultratex_flux2_klein_9b_albedo_lora_bf16.safetensors](https://huggingface.co/Comfy-Org/UltraTex/resolve/main/loras/ultratex_flux2_klein_9b_albedo_lora_bf16.safetensors) | `loras/` |
| **3D** | [ultratex_flux2_klein_9b_metallic_roughness_lora_bf16.safetensors](https://huggingface.co/Comfy-Org/UltraTex/resolve/main/loras/ultratex_flux2_klein_9b_metallic_roughness_lora_bf16.safetensors) | `loras/` |
| **3D** | [flux-2-klein-9b_empty_prompt.safetensors](https://huggingface.co/Comfy-Org/UltraTex/resolve/main/embeddings/flux-2-klein-9b_empty_prompt.safetensors) | `embeddings/` |
| **3D** | [ultratex_flux2_vae_fp32.safetensors](https://huggingface.co/Comfy-Org/UltraTex/resolve/main/vae/ultratex_flux2_vae_fp32.safetensors) | `vae/` |
| **3D** | [birefnet.safetensors](https://huggingface.co/Comfy-Org/BiRefNet/resolve/main/background_removal/birefnet.safetensors) | `background_removal/` |
| **Audio** | [t5gemma_b_b_ul2.safetensors](https://huggingface.co/Comfy-Org/stable-audio-3/resolve/main/text_encoders/t5gemma_b_b_ul2.safetensors) | `text_encoders/` |
| **Audio** | [qwen3.5_2b_bf16.safetensors](https://huggingface.co/Comfy-Org/Qwen3.5/resolve/main/text_encoders/qwen3.5_2b_bf16.safetensors) | `text_encoders/` |
| **Audio** | [stable_audio_3_medium.safetensors](https://huggingface.co/Comfy-Org/stable-audio-3/resolve/main/checkpoints/stable_audio_3_medium.safetensors) | `checkpoints/` |
| **Text to Image** | [qwen_image_vae.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image_ComfyUI/resolve/main/split_files/vae/qwen_image_vae.safetensors) | `vae/` |
| **Text to Image** | [qwen_2.5_vl_7b_fp8_scaled.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image_ComfyUI/resolve/main/split_files/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors) | `text_encoders/` |
| **Text to Image** | [qwen_image_2512_fp8_e4m3fn.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image_ComfyUI/resolve/main/split_files/diffusion_models/qwen_image_2512_fp8_e4m3fn.safetensors) | `diffusion_models/` |
| **Text to Image** | [Qwen-Image-2512-Lightning-4steps-V1.0-fp32.safetensors](https://huggingface.co/lightx2v/Qwen-Image-2512-Lightning/resolve/main/Qwen-Image-2512-Lightning-4steps-V1.0-fp32.safetensors) | `loras/` |
| **Image to Image / Outpaint** | [flux.1-fill-dev-OneReward-transformer_fp8.safetensors](https://huggingface.co/Comfy-Org/OneReward_repackaged/resolve/main/split_files/diffusion_models/flux.1-fill-dev-OneReward-transformer_fp8.safetensors) | `diffusion_models/` |
| **Image to Image / Outpaint** | [flux1-dev-kontext_fp8_scaled.safetensors](https://huggingface.co/Comfy-Org/flux1-kontext-dev_ComfyUI/resolve/main/split_files/diffusion_models/flux1-dev-kontext_fp8_scaled.safetensors) | `diffusion_models/` |
| **Image to Image / Outpaint** | [clip_l.safetensors](https://huggingface.co/comfyanonymous/flux_text_encoders/resolve/main/clip_l.safetensors) | `text_encoders/` |
| **Image to Image / Outpaint** | [ae.safetensors](https://huggingface.co/Comfy-Org/Lumina_Image_2.0_Repackaged/resolve/main/split_files/vae/ae.safetensors) | `vae/` |
| **Image to Image / Outpaint** | [t5xxl_fp16.safetensors](https://huggingface.co/comfyanonymous/flux_text_encoders/resolve/main/t5xxl_fp16.safetensors) | `text_encoders/` |
| **Video** | [gemma_3_12B_it_fp4_mixed.safetensors](https://huggingface.co/Comfy-Org/ltx-2/resolve/main/split_files/text_encoders/gemma_3_12B_it_fp4_mixed.safetensors) | `text_encoders/` |
| **Video** | [ltx-2-spatial-upscaler-x2-1.0.safetensors](https://huggingface.co/Lightricks/LTX-2/resolve/main/ltx-2-spatial-upscaler-x2-1.0.safetensors) | `latent_upscale_models/` |
| **Video** | [ltx-2-19b-distilled-fp8.safetensors](https://huggingface.co/Lightricks/LTX-2/resolve/main/ltx-2-19b-distilled-fp8.safetensors) | `checkpoints/` |

---

### ⚖️ License

GPU-Heater is open-source software licensed under the **GNU AGPLv3**. Any commercial distribution, hosted SaaS deployment, or derivative work must provide public access to its full source code under the identical license terms.

### 🛡️ Legal Disclaimer & Data Architecture

* **Local Data Isolation (`user/profiles/`):** GPU-Heater operates as a strictly local workspace. Each profile stores its sessions, generated multimedia (audio, images, video), database records, settings, uploads, and knowledge base under `user/profiles/<profile-id>/`. Profile metadata is stored in `user/profiles.json`. None of this data is transmitted, collected, or monitored by the developers.
* **No Developer Liability:** GPU-Heater is provided as a neutral, open-source development tool. The authors and contributors explicitly disclaim any liability for how the software is utilized.
* **User Responsibility & Prohibited Use:** Users are solely and strictly responsible for all inputs provided to and outputs generated by the local models. This software must not be used to produce non-consensual synthetic media (deepfakes), defamatory or hateful content, malicious software, or any material that violates applicable local and international laws.

### 🔌 ComfyUI Integration

GPU-Heater supports [ComfyUI](https://github.com/Comfy-Org/ComfyUI) as an external, locally running backend for AI workflows.

ComfyUI is an independent third-party project licensed under the **GNU General Public License v3.0 (GPL-3.0)**.

GPU-Heater may provide installation scripts that download ComfyUI directly from its official repository, along with workflow files designed for use with ComfyUI.

ComfyUI is not owned or developed by the GPU-Heater project. Its source code and use are subject to its own license terms.

* [Official Repository](https://github.com/Comfy-Org/ComfyUI)
* [License (GPL-3.0)](https://github.com/Comfy-Org/ComfyUI/blob/master/LICENSE)

### 🎙️ Speech & AI Framework Dependencies

GPU-Heater uses the following third-party frameworks and models for AI processing, speech generation, and speech recognition:

| Component | License | Official Repository |
| --- | --- | --- |
| PyTorch | BSD-style License (BSD-3-Clause) | [pytorch/pytorch](https://github.com/pytorch/pytorch) |
| Chatterbox TTS | MIT License | [resemble-ai/chatterbox](https://github.com/resemble-ai/chatterbox) |
| OpenAI Whisper | MIT License | [openai/whisper](https://github.com/openai/whisper) |

These components are independently developed third-party projects and remain subject to their respective licenses.

GPU-Heater does not claim ownership of these projects or their associated model weights. Any redistribution must comply with the applicable license and attribution requirements.

Third-party dependencies and packages may carry additional license terms. Users should consult the original repositories and license files for complete information.

### 📚 Third-Party Models & Licenses

GPU-Heater integrates and provides download references for third-party AI models. These models are developed and maintained by their respective authors and organizations and are subject to their own license agreements.

The following licenses apply to the referenced models and components:

| Model / Component | License | Original Repository |
| --- | --- | --- |
| Hunyuan 3D 2.1 | Tencent Hunyuan Community License | [tencent/Hunyuan3D-2.1](https://huggingface.co/tencent/Hunyuan3D-2.1) |
| UltraTex & FLUX.2 Klein 9B | FLUX.2 Non-Commercial / Research License (Base) & UltraTex License | [Comfy-Org/UltraTex](https://huggingface.co/Comfy-Org/UltraTex) |
| BiRefNet | MIT License | [ZhengPeng7/BiRefNet](https://huggingface.co/ZhengPeng7/BiRefNet) |
| Stable Audio 3 | Stability AI Community License | [Comfy-Org/stable-audio-3](https://huggingface.co/Comfy-Org/stable-audio-3) |
| Qwen 3.5 & Qwen-Image 2512 / Qwen2.5-VL | Apache License 2.0 (Qwen Research / Apache 2.0) | [Qwen / Comfy-Org](https://huggingface.co/Comfy-Org/Qwen-Image_ComfyUI) |
| Qwen-Image 2512 Lightning | Apache License 2.0 | [lightx2v/Qwen-Image-2512-Lightning](https://huggingface.co/lightx2v/Qwen-Image-2512-Lightning) |
| FLUX.1 Kontext Dev & FLUX.1 Fill Dev | FLUX.1 [dev] Non-Commercial License | [black-forest-labs/FLUX.1-Kontext-dev](https://huggingface.co/black-forest-labs/FLUX.1-Kontext-dev) |
| OneReward (FLUX.1 Fill Transformer) | CC BY-NC 4.0 | [Comfy-Org/OneReward_repackaged](https://huggingface.co/Comfy-Org/OneReward_repackaged) |
| FLUX Text Encoders (CLIP-L & T5-XXL) | MIT License / Apache License 2.0 | [comfyanonymous/flux_text_encoders](https://huggingface.co/comfyanonymous/flux_text_encoders) |
| FLUX.1 AutoEncoder (`ae.safetensors`) | FLUX.1 [dev] Non-Commercial License | [Comfy-Org/Lumina_Image_2.0_Repackaged](https://huggingface.co/Comfy-Org/Lumina_Image_2.0_Repackaged) |
| LTX-2 & LTX-2 Spatial Upscaler | LTX-2 Community License Agreement | [Lightricks/LTX-2](https://huggingface.co/Lightricks/LTX-2) |
| Gemma 3 12B IT (Text Encoder) | Gemma Terms of Use | [google/gemma-3-12b-it](https://huggingface.co/google/gemma-3-12b-it) |

**Important Notes:**

* GPU-Heater does not claim ownership of any third-party models, weights, or related intellectual property.
* All models are subject to their respective original licenses, terms of use, and restrictions.
* Users are responsible for reviewing and complying with the applicable licenses before downloading, using, modifying, or redistributing these models.
* GPU-Heater is a non-commercial project, but this does not override or grant exceptions to the individual licensing terms of third-party models.
* Model names and repository links are provided for attribution and reference purposes only. Their inclusion does not imply endorsement, sponsorship, or affiliation with their respective developers.
* Some models may have additional restrictions regarding commercial use, redistribution, geographical availability, or derivative works.

For complete and up-to-date licensing information, always refer to the original model repositories and their accompanying license documents.

```

### Yapılan Güncellemeler:
* **Menü ve Depolama Tablosu:** Yeni kategori isimleri (`Text to Image`, `Image to Image / Outpaint`) ve güncel dosya boyutları (`34.9 GB`, `29.4 GB`, `32.4 GB`, `13.9 GB`, `20.0 GB` -> toplam `130.6 GB` model + `~14.9 GB` temel kurulum = `~145.5 GB`) eklendi[cite: 3, 5].
* **Model Referans Tablosu:** Kaldırılan eski modeller (`ControlNet Union`, `sam3.1`, `removal_timestep` vb.) çıkarılıp 23 güncel modelin tamamı doğru `ComfyUI/models/` alt dizinleriyle tabloya işlendi[cite: 3, 5].
* **Lisans Tablosu Genişletildi:** Yeni eklenen tüm modellerin (UltraTex / FLUX.2 Klein 9B, BiRefNet, Qwen 3.5 / Qwen-Image 2512, Qwen Lightning, FLUX.1 Kontext Dev, OneReward, CLIP-L / T5-XXL, Gemma 3 12B) orijinal lisansları ve depoları eklendi.

```