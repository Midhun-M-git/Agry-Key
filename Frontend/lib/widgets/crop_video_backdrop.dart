import 'visible_video.dart';
import 'package:flutter/material.dart';
import 'package:video_player/video_player.dart';

enum CropVideoScene { paddy, coconut, wheat, maize, cotton, pulses }

CropVideoScene? resolveCropVideoScene(String? cropId, String? cropNameEn) {
  final words = '${cropId ?? ''} ${cropNameEn ?? ''}'
      .toLowerCase()
      .split(RegExp('[^a-z]+'))
      .toSet();
  bool matches(String names) => names.split(' ').any(words.contains);
  if (matches('copra coconut')) return CropVideoScene.coconut;
  if (matches('rice paddy')) return CropVideoScene.paddy;
  if (matches('wheat')) return CropVideoScene.wheat;
  if (matches('maize corn')) return CropVideoScene.maize;
  if (matches('cotton kapas')) return CropVideoScene.cotton;
  if (matches('tur arhar moong gram urad pulse pulses lentil chana')) {
    return CropVideoScene.pulses;
  }
  return null;
}

String videoAssetForCrop(CropVideoScene scene) {
  switch (scene) {
    case CropVideoScene.paddy:
      return 'assets/videos/crop-paddy.mp4';
    case CropVideoScene.coconut:
      return 'assets/videos/crop-coconut.mp4';
    case CropVideoScene.wheat:
      return 'assets/videos/crop-wheat.mp4';
    case CropVideoScene.maize:
      return 'assets/videos/crop-maize.mp4';
    case CropVideoScene.cotton:
      return 'assets/videos/crop-cotton.mp4';
    case CropVideoScene.pulses:
      return 'assets/videos/crop-pulses.mp4';
  }
}

class CropVideoBackdrop extends StatelessWidget {
  final String? cropId;
  final String? cropNameEn;
  final bool isSowed;

  const CropVideoBackdrop({
    super.key,
    required this.cropId,
    required this.cropNameEn,
    required this.isSowed,
  });

  @override
  Widget build(BuildContext context) {
    final scene = resolveCropVideoScene(cropId, cropNameEn);
    final asset = scene == null
        ? 'assets/videos/weather-sunny.mp4'
        : videoAssetForCrop(scene);
    return _CropClip(key: ValueKey(asset), asset: asset);
  }
}

class _CropClip extends StatefulWidget {
  const _CropClip({super.key, required this.asset});
  final String asset;
  @override
  State<_CropClip> createState() => _CropClipState();
}

class _CropClipState extends State<_CropClip>
    with WidgetsBindingObserver, VisibleVideo {
  @override
  bool get incomeCard => true;

  @override
  void initState() {
    super.initState();
    loadAsset(widget.asset);
  }

  @override
  Widget build(BuildContext context) {
    return visibleOnly(Stack(
      fit: StackFit.expand,
      children: [
        if (video != null && video!.value.isInitialized)
          FittedBox(
            fit: BoxFit.cover,
            child: SizedBox(
              width: video!.value.size.width,
              height: video!.value.size.height,
              child: VideoPlayer(video!),
            ),
          )
        else
          stillFrame(widget.asset),
        DecoratedBox(
          decoration: BoxDecoration(
            gradient: LinearGradient(
              begin: Alignment.centerLeft,
              end: Alignment.centerRight,
              colors: [
                Colors.black.withValues(alpha: 0.82),
                Colors.black.withValues(alpha: 0.60),
                Colors.black.withValues(alpha: 0.32),
              ],
            ),
          ),
        ),
      ],
    ));
  }
}
