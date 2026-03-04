import os
import time
from PIL import Image
from transformers import BlipProcessor, BlipForConditionalGeneration
from tqdm import tqdm

start_time = time.time()
print("🚀 Starting curb classification...")

# === Load BLIP model ===
print("🔄 Loading BLIP processor and model...")
processor = BlipProcessor.from_pretrained("Salesforce/blip-vqa-base")
model = BlipForConditionalGeneration.from_pretrained("Salesforce/blip-vqa-base")
print("✅ Model loaded.")

# === Define image folder ===
IMAGE_DIR = "nyc_traffic_images/frame_1"
print(f"📂 Scanning images in: {IMAGE_DIR}")
results = []

# === Define your question ===
question = "Does this location have a curb or legal street parking?"
print(f"❓ Classification prompt: \"{question}\"")

# === Process images ===
image_files = [f for f in os.listdir(IMAGE_DIR) if f.lower().endswith(('.jpg', '.jpeg', '.png'))]
print(f"🖼️ Found {len(image_files)} image(s) to classify.\n")

for idx, fname in enumerate(tqdm(image_files)):
    path = os.path.join(IMAGE_DIR, fname)
    try:
        print(f"\n➡️ [{idx+1}/{len(image_files)}] Processing: {fname}")
        image = Image.open(path).convert("RGB")

        # Format for model
        inputs = processor(image, question, return_tensors="pt")
        output = model.generate(**inputs)
        answer = processor.decode(output[0], skip_special_tokens=True).lower()

        print(f"🔍 Model Answer: {answer}")
        has_curb = "yes" in answer
        results.append(f"{fname},has_curb:{has_curb}")

    except Exception as e:
        print(f"⚠️ Error processing {fname}: {e}")
        results.append(f"{fname},has_curb:ERROR")

# === Save results ===
csv_path = "curb_classification_results.csv"
with open(csv_path, "w") as f:
    f.write("filename,has_curb\n")
    for line in results:
        f.write(line + "\n")

end_time = time.time()
print(f"\n✅ Done! Results saved to: {csv_path}")
print(f"🕒 Total time: {round(end_time - start_time, 2)} seconds")
