import pandas as pd
import folium

# === CONFIG ===
camera_ids = [
    "0ff11926-fcf0-4e3b-8aea-ffc0ea4f2228",
    "1c51b3ec-3d29-4025-928d-4e182e7c0bd5",
    "6a5f91d8-042f-4678-a722-2c3c560dedf2",
    "547cd268-58f9-4a84-a235-dbaa0432d79a",
    "74707723-013b-4bf1-9a8b-c209dbf71984",
    "f5c6fd9c-8e5b-4c3c-8c3e-31233678f15b"
]
CSV_PATH = 'nyc_cameras_full.csv' # Should contain: id, lat, lon, name (optional)
# === Load CSV
df = pd.read_csv(CSV_PATH, encoding="ISO-8859-1")  # fallback encoding


# === Filter to selected cameras by UUID
df_filtered = df[df["uuid"].isin(camera_ids)]

# === Create the map centered on average location
map_center = [df_filtered["latitude"].mean(), df_filtered["longitude"].mean()]
m = folium.Map(
    location=map_center,
    zoom_start=13,
    tiles="CartoDB positron"  # Can change to "CartoDB dark_matter" for dark mode
)

# === Add markers
for _, row in df_filtered.iterrows():
    popup_content = f"""
    <strong>{row['name']}</strong><br>
    Area: {row['area']}<br>
    <img src="{row['imageUrl']}" width="300px">
    """
    folium.Marker(
        location=[row["latitude"], row["longitude"]],
        popup=folium.Popup(popup_content, max_width=300),
        icon=folium.Icon(color="blue", icon="camera", prefix="fa")
    ).add_to(m)

# === Save map
m.save("nyc_camera_map.html")
print("✅ Map saved as 'nyc_camera_map.html'")