"""
Client script to test the Sentinel-2 Processing API

Usage:
  python api_client.py

This script demonstrates how to:
1. Submit a processing request with parcel data
2. Check job status
3. Download results
"""

import json
import time
from pathlib import Path

import requests

# API endpoint
API_URL = "http://localhost:8000"

# Example parcel data (simplified Oliver grove)
SAMPLE_REQUEST = {
    "parcels": [
        {
            "id": "Parcelle_1",
            "name": "Parcelle_1",
            "area_ha": 5.0,
            "coordinates": [
                {"lat": 43.5, "lng": 3.5},
                {"lat": 43.505, "lng": 3.5},
                {"lat": 43.505, "lng": 3.505},
                {"lat": 43.5, "lng": 3.505}
            ]
        },
        {
            "id": "Neutre_3",
            "name": "Neutre_3",
            "area_ha": 3.0,
            "coordinates": [
                {"lat": 43.51, "lng": 3.51},
                {"lat": 43.515, "lng": 3.51},
                {"lat": 43.515, "lng": 3.515},
                {"lat": 43.51, "lng": 3.515}
            ]
        }
    ]
}


def submit_job(request_data: dict) -> str:
    """Submit a processing job and return job_id."""
    print("\n" + "=" * 70)
    print("📤 Submitting processing request...")
    print("=" * 70)

    response = requests.post(
        f"{API_URL}/process",
        json=request_data,
        timeout=30
    )

    if response.status_code != 200:
        print(f"❌ Error: {response.status_code}")
        print(response.text)
        raise Exception("Failed to submit job")

    data = response.json()
    job_id = data["job_id"]

    print(f"\n✅ Job submitted successfully!")
    print(f"   Job ID: {job_id}")
    print(f"   Status URL: {API_URL}/status/{job_id}")

    return job_id


def check_status(job_id: str) -> dict:
    """Check job status."""
    response = requests.get(
        f"{API_URL}/status/{job_id}",
        timeout=10
    )

    if response.status_code != 200:
        print(f"❌ Error: {response.status_code}")
        raise Exception(f"Failed to check status: {response.text}")

    return response.json()


def wait_for_completion(job_id: str, max_wait: int = 3600, check_interval: int = 5):
    """Wait for job to complete."""
    print("\n" + "=" * 70)
    print("⏳ Waiting for processing to complete...")
    print("=" * 70)

    start_time = time.time()

    while time.time() - start_time < max_wait:
        status = check_status(job_id)

        print(f"\n[{time.strftime('%H:%M:%S')}] Status: {status['status'].upper()}", end="")

        if status["status"] == "processing":
            print(" (processing...)")
            time.sleep(check_interval)
            continue

        elif status["status"] == "completed":
            print(" ✅")
            return status

        elif status["status"] == "failed":
            print(" ❌")
            print(f"Error: {status['error']}")
            raise Exception(f"Job failed: {status['error']}")

        else:
            print()
            time.sleep(check_interval)

    raise TimeoutError(f"Job did not complete within {max_wait} seconds")


def get_results(job_id: str) -> dict:
    """Get job results."""
    print("\n" + "=" * 70)
    print("📊 Fetching results...")
    print("=" * 70)

    response = requests.get(
        f"{API_URL}/results/{job_id}",
        timeout=10
    )

    if response.status_code != 200:
        print(f"❌ Error: {response.status_code}")
        raise Exception(f"Failed to get results: {response.text}")

    return response.json()


def download_file(job_id: str, filename: str, output_path: Path = None):
    """Download a result file."""
    if output_path is None:
        output_path = Path(filename)

    print(f"\n📥 Downloading {filename}...")

    response = requests.get(
        f"{API_URL}/download/{job_id}/{filename}",
        timeout=60
    )

    if response.status_code != 200:
        print(f"❌ Error: {response.status_code}")
        raise Exception(f"Failed to download: {response.text}")

    with open(output_path, "wb") as f:
        f.write(response.content)

    print(f"✅ Saved to {output_path}")


def main():
    """Main test flow."""
    print("\n" + "=" * 70)
    print("🛰️  SENTINEL-2 API CLIENT")
    print("=" * 70)

    try:
        # Check if API is running
        print("\n🔍 Checking API connectivity...")
        response = requests.get(f"{API_URL}/", timeout=5)
        print(f"✅ API is running!")

    except requests.exceptions.ConnectionError:
        print("\n❌ Cannot connect to API at {API_URL}")
        print("   Make sure to start the API with: python api.py")
        return

    try:
        # 1. Submit job
        job_id = submit_job(SAMPLE_REQUEST)

        # 2. Wait for completion
        final_status = wait_for_completion(job_id)

        # 3. Get results
        results = get_results(job_id)

        # 4. Display results
        print("\n" + "=" * 70)
        print("📈 RESULTS")
        print("=" * 70)

        summary = results["results"]["summary"]
        print(f"\n✅ Processing completed!")
        print(f"   Generated files:")
        print(f"   - CSV files: {summary['total_csv']}")
        print(f"   - JSON files: {summary['total_json']}")
        print(f"   - NPY files: {summary['total_npy']}")
        print(f"   Output: {summary['output_directory']}")

        # 5. List available files
        print(f"\n📁 CSV Files:")
        for f in results["results"]["csv_files"]:
            print(f"   - {f['filename']} ({f['size_bytes']} bytes)")

        print(f"\n📁 JSON Files:")
        for f in results["results"]["json_files"]:
            print(f"   - {f['filename']} ({f['size_bytes']} bytes)")

        print(f"\n📁 NPY Files:")
        for f in results["results"]["npy_files"]:
            print(f"   - {f['filename']} ({f['size_bytes']} bytes)")

        # 6. Download a sample JSON file if available
        if results["results"]["json_files"]:
            first_json = results["results"]["json_files"][0]["filename"]
            print(f"\n" + "=" * 70)
            print("📥 DOWNLOADING SAMPLE")
            print("=" * 70)
            try:
                download_file(job_id, first_json, Path("downloaded_stats.json"))

                # Display the downloaded file content
                with open("downloaded_stats.json", "r") as f:
                    data = json.load(f)
                    print("\n📋 File content preview:")
                    print(json.dumps(data, indent=2)[:500] + "...")

            except Exception as e:
                print(f"Note: Could not download file: {e}")

        print("\n" + "=" * 70)
        print("✅ TEST COMPLETED SUCCESSFULLY")
        print("=" * 70)

    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    main()
