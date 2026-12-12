# Agry-Key Flutter Application

The mobile and web frontend for Agry-Key is built with Flutter. It provides the user-facing experience for regional market intelligence, farm profiles, voice interactions, and agricultural information.

## Prerequisites

- Flutter SDK (includes Dart)
- Android Studio or VS Code
- An Android emulator, physical device, or supported web browser

Verify your Flutter installation:

```bash
flutter doctor
```

## Setup

From the repository root:

```bash
cd Frontend
flutter pub get
flutter run
```

To run on web:

```bash
flutter run -d chrome
```

## Backend URL

Configure the app to use a local or hosted Agry-Key backend before testing API-dependent features. Keep environment-specific host values out of committed secrets/configuration.

For an Android emulator reaching a backend on the host machine, the host is commonly available at:

```text
http://10.0.2.2:8000
```

`localhost:8000` may refer to the emulator itself, rather than your development machine.

## Build an Android APK

```bash
flutter build apk --release
```

The generated APK is typically located at:

```text
build/app/outputs/flutter-apk/app-release.apk
```

## Tests and Analysis

```bash
flutter test
flutter analyze
```

## Automated Builds

GitHub Actions builds release APKs through [build-mobile-app.yml](../.github/workflows/build-mobile-app.yml). See the [root project README](../README.md) for release and download details.

## Resources

- [Flutter documentation](https://docs.flutter.dev/)
- [Flutter codelab](https://docs.flutter.dev/get-started/codelab)
- [Root project README](../README.md)
