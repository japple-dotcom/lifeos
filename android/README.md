# Life OS phone app (Android)

Starts the car programme when the phone joins the car's Bluetooth, and says the radio's breaks on the phone.
It can only start and stop the radio and say its breaks.

- Get it: Life OS > Settings > Radio > **Download the Life OS phone app** (signed by your own Life OS), then
  **Link the Life OS phone app** on the same phone, and choose your car.
- Build: `android/build.sh [out]` with `ANDROID_HOME` set (platforms;android-34, build-tools;34.0.0, JDK 17).
  It makes `LifeOS-Helper-unsigned.apk`; the release publishes that, and each Life OS signs it (`lifeos/apksign.py`).
- Check a signature: `python packaging/sign_helper.py unsigned.apk signed.apk && apksigner verify -v signed.apk`.
