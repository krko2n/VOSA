"""Request graphs for the generators, with the settings of ComfyUI's own workflows for these models."""
from paths import COMFY


class G:
    """Collects nodes: g.add(type, **inputs) returns a function that gives the wire to output n."""

    def __init__(self):
        self.nodes = {}

    def add(self, kind, **inputs):
        k = str(len(self.nodes) + 1)
        self.nodes[k] = {"class_type": kind, "inputs": {a.replace("__", "."): (v(0) if callable(v) else v) for a, v in inputs.items()}}
        return lambda n=0: [k, n]


SIZES = {"square": (1024, 1024), "portrait": (832, 1216), "landscape": (1216, 832), "wide": (1344, 768)}


def size(p, small):
    w, h = SIZES[p.get("shape") or "square"]
    return (w // 2 // 32 * 32, h // 2 // 32 * 32) if small else (w, h)


# Pictures without refusals, best first (compared on 27 Dec 2026); each needs the settings of its maker, with those of the normal model they look bad: (name, steps, guidance, sampler, what to avoid, fast add-on)
FREE_IMAGE = {
    "NoctQ_V4_int8_convrot.safetensors": ("Noct Q V4", 25, 3, "euler", "low quality, blurry, deformed, watermark", None),
    "qwen-image-2.1-omni-v0.2-INT8-ConvRot-comfy.safetensors": ("Omni v0.2", 8, 1, "er_sde", " ", "chatrlabs-omni-turbo-v0.2-8step-fp32.safetensors"),
    "qwen_image_2.1_uncensored_int8_convrot.safetensors": ("Qwen Image 2.1 Uncensored", 35, 5, "er_sde", " ", None)}
FREE_FILE = next((f for f in FREE_IMAGE if (COMFY / "ComfyUI/models/diffusion_models" / f).exists()), "NoctQ_V4_int8_convrot.safetensors")


def qwen_image(p, seed, small, model):
    _, steps, cfg, sampler, avoid, addon = FREE_IMAGE.get(model, ("", 25, 1, "euler", "", None))
    g = G()
    w, h = size(p, small)
    clip = g.add("CLIPLoader", clip_name="qwen3vl_8b_int8_convrot.safetensors", type="qwen_image", device="default")
    unet = g.add("QwenImage21Cache", model=g.add("UNETLoader", unet_name=model, weight_dtype="default"), device="auto", dtype="default")
    if addon:
        unet = g.add("LoraLoaderModelOnly", model=unet, lora_name=addon, strength_model=1.0)
    text = g.add("TextEncodeQwenImage21", clip=clip, prompt=p["prompt"], negative_prompt=avoid, resolution=1024)
    latent = g.add("EmptyLatentImage", width=w, height=h, batch_size=1)
    s = g.add("KSampler", model=unet, positive=text(0), negative=text(1), latent_image=latent, seed=seed, steps=min(steps, 12) if small else steps, cfg=cfg, sampler_name=sampler, scheduler="simple", denoise=1)
    g.add("SaveImage", images=g.add("VAEDecode", samples=s, vae=g.add("VAELoader", vae_name="qwen_image_2.1_vae_bf16.safetensors")), filename_prefix="image")
    return g.nodes


def chroma(p, seed, small, model):
    g = G()
    w, h = size(p, small)
    clip = g.add("T5TokenizerOptions", clip=g.add("CLIPLoader", clip_name="t5xxl_fp8_e4m3fn_scaled.safetensors", type="chroma", device="default"), min_padding=0, min_length=0)
    unet = g.add("ModelSamplingAuraFlow", model=g.add("UNETLoader", unet_name=model, weight_dtype="default"), shift=1)
    guide = g.add("CFGGuider", model=unet, positive=g.add("CLIPTextEncode", text=p["prompt"], clip=clip),
                  negative=g.add("CLIPTextEncode", text=p.get("negative") or "low quality, blurry, deformed, watermark", clip=clip), cfg=3.5)
    s = g.add("SamplerCustomAdvanced", noise=g.add("RandomNoise", noise_seed=seed), guider=guide, sampler=g.add("KSamplerSelect", sampler_name="euler"),
              sigmas=g.add("BasicScheduler", model=unet, scheduler="beta", steps=14 if small else 26, denoise=1), latent_image=g.add("EmptySD3LatentImage", width=w, height=h, batch_size=1))
    g.add("SaveImage", images=g.add("VAEDecode", samples=s, vae=g.add("VAELoader", vae_name="ae.safetensors")), filename_prefix="image")
    return g.nodes


def edit(p, seed, small, model):
    g = G()
    img = g.add("FluxKontextImageScale", image=g.add("LoadImage", image=p["image"]))
    vae = g.add("VAELoader", vae_name="qwen_image_vae.safetensors")
    clip = g.add("CLIPLoader", clip_name="qwen_2.5_vl_7b_fp8_scaled.safetensors", type="qwen_image", device="default")
    unet = g.add("CFGNorm", model=g.add("ModelSamplingAuraFlow", model=g.add("UNETLoader", unet_name=model, weight_dtype="default"), shift=3.1), strength=1, pre_cfg=False)
    unet = g.add("LoraLoaderModelOnly", model=unet, lora_name="Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors", strength_model=1)
    cond = [g.add("FluxKontextMultiReferenceLatentMethod", conditioning=g.add("TextEncodeQwenImageEditPlus", clip=clip, vae=vae, image1=img, prompt=t),
                  reference_latents_method="index_timestep_zero") for t in (p["prompt"], "")]
    s = g.add("KSampler", model=unet, positive=cond[0], negative=cond[1], latent_image=g.add("VAEEncode", pixels=img, vae=vae), seed=seed, steps=4, cfg=1,
              sampler_name="euler", scheduler="simple", denoise=1)
    g.add("SaveImage", images=g.add("VAEDecode", samples=s, vae=vae), filename_prefix="edit")
    return g.nodes


def ltx(p, seed, small, model):
    """LTX 2.5 in two passes, as its maker does it: half size, then the upscaler and a short second pass. With sound. An image can be the first frame."""
    g = G()
    w, h = {"portrait": (704, 1280), "square": (960, 960)}.get(p.get("shape"), (1280, 704))
    if small:
        w, h = w // 2 // 64 * 64, h // 2 // 64 * 64
    fps, sec = 24, 2 if small else max(2, min(int(p.get("seconds") or 5), 10))
    frames = sec * fps + 1
    unet = g.add("UNETLoader", unet_name=model, weight_dtype="default")
    vae = g.add("VAELoader", vae_name="ltx-2.5-video-vae-bf16.safetensors")
    avae = g.add("VAELoader", vae_name="ltx-2.5-audio-vae-bf16.safetensors")
    clip = g.add("CLIPLoader", clip_name="gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors", type="ltxv", device="default")  # also for the uncensored model: with its own reader it followed the wish less
    cond = g.add("LTXVConditioning", positive=g.add("CLIPTextEncode", text=p["prompt"], clip=clip),
                 negative=g.add("CLIPTextEncode", text=p.get("negative") or "pc game, console game, video game, cartoon, childish, ugly", clip=clip), frame_rate=fps)
    guide = g.add("LTXVDualCFGGuider", model=unet, positive=cond(0), negative=cond(1), video_cfg=1, audio_cfg=1)
    first = None
    if p.get("image"):
        first = g.add("LTXVPreprocess", image=g.add("ImageScale", image=g.add("LoadImage", image=p["image"]), upscale_method="lanczos", width=w, height=h, crop="center"), img_compression=18)

    def begin(latent, strength):
        return g.add("LTXVImgToVideoInplace", vae=vae, image=first, latent=latent, strength=strength, bypass=False) if first else latent
    v = begin(g.add("EmptyLTXVLatentVideo", width=w // 2, height=h // 2, length=frames, batch_size=1), 0.7)
    a = g.add("LTXVEmptyLatentAudio", frames_number=frames, frame_rate=fps, batch_size=1, audio_vae=avae)
    s = g.add("SamplerCustomAdvanced", noise=g.add("RandomNoise", noise_seed=seed), guider=guide, sampler=g.add("KSamplerSelect", sampler_name="euler_ancestral"),
              sigmas=g.add("ManualSigmas", sigmas="1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0"),
              latent_image=g.add("LTXVConcatAVLatent", video_latent=v, audio_latent=a))
    half = g.add("LTXVSeparateAVLatent", av_latent=s)
    up = g.add("LTXVLatentUpsampler", samples=half(0), upscale_model=g.add("LatentUpscaleModelLoader", model_name="ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors"), vae=vae)
    s2 = g.add("SamplerCustomAdvanced", noise=g.add("RandomNoise", noise_seed=seed + 1), guider=guide, sampler=g.add("KSamplerSelect", sampler_name="euler_ancestral"),
               sigmas=g.add("ManualSigmas", sigmas="0.85, 0.7250, 0.4219, 0.0"),
               latent_image=g.add("LTXVConcatAVLatent", video_latent=begin(up, 1), audio_latent=half(1)))
    out = g.add("LTXVSeparateAVLatent", av_latent=s2)
    vid = g.add("CreateVideo", images=g.add("VAEDecodeTiled", samples=out(0), vae=vae, tile_size=512, overlap=64, temporal_size=64, temporal_overlap=16), fps=fps,
                audio=g.add("LTXVAudioVAEDecode", samples=out(1), audio_vae=avae))
    g.add("SaveVideo", video=vid, filename_prefix="video", format="mp4", format__codec="h264", codec="h264")
    return g.nodes


SINGS = {"en": "English", "cs": "Czech", "de": "German", "es": "Spanish", "fr": "French", "it": "Italian", "ja": "Japanese"}


def flash(p, seed, small, model):
    """ACE-Music V1 Flash writes a score and a plan first, then the song. One file holds everything it needs."""
    g = G()
    sec = 15 if small else max(10, min(int(p.get("seconds") or 90), 240))
    words = "" if (p.get("lyrics") or "").strip().lower() in ("", "[instrumental]") else p["lyrics"]
    about = f"{p['tags']}. {max(40, min(int(p.get('bpm') or 110), 220))} BPM, 4/4, {p.get('key') or 'C major'}, " + (f"{SINGS.get(p.get('language') or 'en', '')} vocals".strip() if words else "instrumental, no vocals") + "."
    m = g.add("CheckpointLoaderSimple", ckpt_name=model)
    same = {"caption": about, "lyrics": words, "duration": sec, "seed": seed}
    abc = g.add("AceMusicFlashGenerateABC", clip=m(1), **same, plan_mode="generate", max_abc_tokens=8192)
    song = g.add("TextEncodeAceMusicFlash", clip=m(1), **same, use_abc=False, plan_mode="use supplied plan", plan_mode__plan=abc(1), abc=abc(0))
    s = g.add("KSampler", model=m(0), positive=song(0), negative=g.add("ConditioningZeroOut", conditioning=song(0)), latent_image=g.add("EmptyAceMusicFlashLatentAudio", seconds=song(1), batch_size=1),
              seed=seed, steps=15, cfg=1, sampler_name="ab3", scheduler="simple", denoise=1)
    g.add("SaveAudioAdvanced", audio=g.add("VAEDecodeAudio", samples=s, vae=m(2)), filename_prefix="music", format="mp3", format__quality="V0")
    return g.nodes


def shape3d(p, seed, small, model):
    """Photo to a textured GLB. Pixal3D and Trellis 2 share the stages; they differ in how they read the photo."""
    g = G()
    pixal = "pixal" in model
    img = g.add("LoadImage", image=p["image"])
    mask = g.add("RemoveBackground", bg_removal_model=g.add("LoadBackgroundRemovalModel", bg_removal_name="birefnet.safetensors"), image=img)
    cut = g.add("ImageCropToMask", images=img, masks=mask, width=1024, height=1024, pad_factor=1.1 if pixal else 1.0, grow_mask=0, background="#000000")
    look = g.add("CLIPVisionLoader", clip_name="dino_v3_L_naf_fp32.safetensors")
    if pixal:
        geo = g.add("MoGeInference", moge_model=g.add("LoadMoGeModel", model_name="moge_2_vitl_normal_fp16.safetensors"), image=cut, resolution_level=9, fov_x_degrees=0,
                    batch_size=4, force_projection=True, apply_mask=True, refine_steps=3)
        cond = g.add("Pixal3DConditioning", clip_vision_model=look, image=cut, camera_angle_x=g.add("MoGeGeometryToFOV", moge_geometry=geo, axis="horizontal", unit="degrees"))
    else:
        cond = g.add("Trellis2Conditioning", clip_vision_model=look, image=cut)
    unet = g.add("UNETLoader", unet_name=model, weight_dtype="default")
    svae, tvae = (g.add("VAELoader", vae_name=f"trellis_2_{k}_vae_bf16.safetensors") for k in ("shape", "texture"))

    def sample(m, pos, neg, lat, n, cfg, sched="normal"):
        return g.add("KSampler", model=m, positive=pos, negative=neg, latent_image=lat, seed=seed + n, steps=12, cfg=cfg, sampler_name="euler", scheduler=sched, denoise=1)
    m1 = g.add("ModelSamplingSD3", model=g.add("RescaleCFG", model=g.add("CFGOverride", model=unet, cfg=1, start_percent=0.667, end_percent=1), multiplier=0.7), shift=5)
    m2 = g.add("RescaleCFG", model=g.add("CFGOverride", model=unet, cfg=1, start_percent=0.769, end_percent=1), multiplier=0.5)
    vox = g.add("VaeDecodeStructureTrellis2", samples=sample(m1, cond(0), cond(1), g.add("EmptyTrellis2LatentStructure", batch_size=1), 0, 7.5), vae=svae, resolution="32")
    st = g.add("Trellis2ShapeStage", positive=cond(0), negative=cond(1), voxel=vox)
    shape = sample(m2, st(0), st(1), st(2), 1, 7.5)
    if not small:
        up = g.add("Trellis2UpsampleStage", positive=st(0), negative=st(1), shape_latent=shape, vae=svae, target_resolution="1024")
        st, shape = up, sample(m2, up(0), up(1), up(2), 1, 7.5, "simple")
    mesh = g.add("VaeDecodeShapeTrellis", samples=shape, vae=svae)
    tx = g.add("Trellis2TextureStage", positive=st(0), negative=st(1), shape_latent=shape)
    colors = g.add("VaeDecodeTextureTrellis", samples=sample(unet, tx(0), tx(1), tx(2), 2, 1), vae=tvae, shape_subdivides=mesh(1))
    low = g.add("MeshSmoothNormals", mesh=g.add("DecimateMesh", mesh=mesh, target_face_count=60000 if small else 250000, placement_mode="midpoint"), crease_angle=180)
    g.add("SaveGLB", mesh=g.add("PaintMesh", mesh=low, voxel_colors=colors), filename_prefix="model")
    return g.nodes


# id: (what it makes, tier, real name, abliterated, one line, file, graph)
GENERATORS = {
    "image-large": ("image", "Image Large", "Qwen Image 2.1", False, "most detail, best for text in a picture", "qwen_image_2.1_int8_convrot.safetensors", qwen_image),
    "image-medium": ("image", "Image Medium", "Chroma1 HD", False, "softer, freer styles", "Chroma1-HD-fp8mixed.safetensors", chroma),
    "image-large-u": ("image", "Image Large", FREE_IMAGE[FREE_FILE][0], True, "without refusals", FREE_FILE, qwen_image),
    "edit-large": ("edit", "Photo edit Large", "Qwen Image Edit 2511", False, "changes a picture you attach", "qwen_image_edit_2511_int8_convrot.safetensors", edit),
    "video-large": ("video", "Video Large", "LTX 2.5 22B", False, "with sound, up to 10 seconds", "ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors", ltx),
    "video-large-u": ("video", "Video Large", "LTX 2.5 Uncensored", True, "without refusals", "ltx25_uncensored_v1.1-int8.safetensors", ltx),
    "music-medium": ("music", "Music Medium", "ACE-Music V1 Flash", False, "newer, sings in 30 languages", "ace_music_v1_flash_int8_convrot.safetensors", flash),
    "3d-large": ("3d", "3D Large", "Pixal3D", False, "follows the photo more closely", "pixal3d_int8_convrot.safetensors", shape3d),
    "3d-medium": ("3d", "3D Medium", "Trellis 2", False, "fills in what the photo hides", "trellis_2_int8_convrot.safetensors", shape3d),
}
