import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:video_player/video_player.dart';
import 'package:visibility_detector/visibility_detector.dart';

final _incomePlaying = ValueNotifier<Key?>(null);
final _singlePlayer = _readMemoryPolicy();

Future<bool> _readMemoryPolicy() async {
  try {
    return await const MethodChannel('agrikey/media')
            .invokeMethod<bool>('singlePlayer') ??
        true;
  } catch (_) {
    return true;
  }
}

mixin VisibleVideo<T extends StatefulWidget> on State<T>
    implements WidgetsBindingObserver {
  static const _enableMotion =
      bool.fromEnvironment('AGRY_ENABLE_DECORATIVE_MOTION', defaultValue: true);
  String? _asset;
  bool _active = false;
  bool _limited = true;
  bool get incomeCard => false;
  final _visibilityKey = UniqueKey();
  bool _onScreen = false;
  bool _current = false;
  bool _foreground = true;
  int _generation = 0;
  Future<void> _controllerTransition = Future<void>.value();
  VideoPlayerController? video;

  Widget stillFrame(String asset) => Image.asset(
        asset
            .replaceFirst('assets/videos/', 'assets/images/')
            .replaceFirst('.mp4', '.webp'),
        fit: BoxFit.cover,
        cacheWidth: 640,
        excludeFromSemantics: true,
        filterQuality: FilterQuality.low,
        errorBuilder: (_, __, ___) =>
            const ColoredBox(color: Color(0xff194334)),
      );

  @override
  void initState() {
    super.initState();
    if (!_enableMotion) return;
    WidgetsBinding.instance.addObserver(this);
    if (!incomeCard) {
      _incomePlaying.addListener(_onPriorityChanged);
      _singlePlayer.then((limited) {
        if (!mounted) return;
        _limited = limited;
        _sync();
      });
    }
    _foreground = WidgetsBinding.instance.lifecycleState == null ||
        WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (!_enableMotion) return;
    _current =
        (ModalRoute.isCurrentOf(context) ?? true) && TickerMode.of(context);
    _sync();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _foreground = state == AppLifecycleState.resumed;
    _sync();
  }

  Widget visibleOnly(Widget child) {
    if (!_enableMotion) return child;
    return VisibilityDetector(
      key: _visibilityKey,
      onVisibilityChanged: (info) {
        if (!mounted) return;
        _onScreen = info.visibleFraction >= 0.25;
        _sync();
      },
      child: child,
    );
  }

  void _onPriorityChanged() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _sync();
    });
    WidgetsBinding.instance.ensureVisualUpdate();
  }

  void _sync() {
    final active = _foreground &&
        _current &&
        _onScreen &&
        (incomeCard || !_limited || _incomePlaying.value == null);
    if (active == _active) return;
    _active = active;
    if (incomeCard) {
      if (active) {
        _incomePlaying.value = _visibilityKey;
      } else if (_incomePlaying.value == _visibilityKey) {
        _incomePlaying.value = null;
      }
    }
    if (active && _asset != null) {
      _open(_asset!);
      return;
    }
    _generation++;
    _enqueueControllerTransition(() async {
      final previous = video;
      if (previous == null) return;
      if (mounted) setState(() => video = null);
      await previous.dispose();
    });
  }

  Future<void> loadAsset(String asset) async {
    if (!_enableMotion) return;
    _asset = asset;
    if (_active) await _open(asset);
  }

  Future<void> _open(String asset) async {
    final generation = ++_generation;
    await _enqueueControllerTransition(() async {
      if (!mounted || generation != _generation || !_active) return;
      final previous = video;
      if (previous != null) {
        setState(() => video = null);
        await previous.dispose();
      }
      if (!mounted || generation != _generation || !_active) return;
      final next = VideoPlayerController.asset(asset,
          videoPlayerOptions: VideoPlayerOptions(mixWithOthers: true));
      try {
        await next.initialize();
        if (!mounted || generation != _generation || !_active) {
          await next.dispose();
          return;
        }
        await next.setLooping(true);
        await next.setVolume(0);
        if (mounted && generation == _generation && _active) await next.play();
      } catch (_) {
        await next.dispose();
        if (_incomePlaying.value == _visibilityKey &&
            generation == _generation) {
          _incomePlaying.value = null;
        }
        return;
      }
      if (!mounted || generation != _generation || !_active) {
        await next.dispose();
        return;
      }
      setState(() => video = next);
    });
  }

  Future<void> _enqueueControllerTransition(
      Future<void> Function() transition) {
    final queued = _controllerTransition
        .then((_) => transition())
        .catchError((Object _) {});
    _controllerTransition = queued;
    return queued;
  }

  @override
  void dispose() {
    _generation++;
    if (incomeCard && _active) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (_incomePlaying.value == _visibilityKey) _incomePlaying.value = null;
      });
    } else if (!incomeCard) {
      _incomePlaying.removeListener(_onPriorityChanged);
    }
    if (_enableMotion) WidgetsBinding.instance.removeObserver(this);
    final currentVideo = video;
    video = null;
    currentVideo?.dispose();

    super.dispose();
  }
}
