import 'dart:math' as math;

import 'package:flutter/material.dart';

/// Lightweight animated agricultural scenery for the upper profile header.
///
/// Renders soft sky, subtle sunlight/clouds, distant hills, a small farmhouse,
/// coconut palm silhouettes, layered paddy fields, and gently floating leaves
/// using a single [CustomPainter] inside a [RepaintBoundary] and [IgnorePointer].
/// Respects the platform's reduced-motion preference.
class AgriculturalHeaderBackground extends StatefulWidget {
  final double height;

  const AgriculturalHeaderBackground({super.key, this.height = 290});

  @override
  State<AgriculturalHeaderBackground> createState() =>
      _AgriculturalHeaderBackgroundState();
}

class _AgriculturalHeaderBackgroundState
    extends State<AgriculturalHeaderBackground>
    with SingleTickerProviderStateMixin {
  late final AnimationController _controller;
  bool _reduceMotion = false;

  @override
  void initState() {
    super.initState();
    _controller = AnimationController(
      vsync: this,
      duration: const Duration(seconds: 16),
    );
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final disableAnimations = MediaQuery.disableAnimationsOf(context);
    if (disableAnimations != _reduceMotion) {
      _reduceMotion = disableAnimations;
    }
    if (_reduceMotion) {
      if (_controller.isAnimating) {
        _controller.stop();
      }
      _controller.value = 0.25;
    } else if (!_controller.isAnimating) {
      _controller.repeat();
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return IgnorePointer(
      child: RepaintBoundary(
        child: SizedBox(
          width: double.infinity,
          height: widget.height,
          child: AnimatedBuilder(
            animation: _controller,
            builder: (context, _) {
              return CustomPaint(
                painter: _AgriculturalScenePainter(
                  progress: _controller.value,
                  reduceMotion: _reduceMotion,
                ),
                size: Size.infinite,
              );
            },
          ),
        ),
      ),
    );
  }
}

class _AgriculturalScenePainter extends CustomPainter {
  final double progress;
  final bool reduceMotion;

  const _AgriculturalScenePainter({
    required this.progress,
    required this.reduceMotion,
  });

  @override
  void paint(Canvas canvas, Size size) {
    final w = size.width;
    final h = size.height;
    final phase = progress * 2 * math.pi;

    // 1. Soft morning sky fading cleanly into the page surface
    final skyRect = Rect.fromLTWH(0, 0, w, h);
    final skyPaint = Paint()
      ..shader = const LinearGradient(
        begin: Alignment.topCenter,
        end: Alignment.bottomCenter,
        colors: [Color(0xFFCDE9F6), Color(0xFFE6F4EA), Color(0xFFF4FAF4)],
        stops: [0.0, 0.62, 1.0],
      ).createShader(skyRect);
    canvas.drawRect(skyRect, skyPaint);

    // 2. Subtle warm sun and gentle halo near the horizon
    final sunCenter = Offset(w * 0.24, h * 0.44);
    final sunPulse = reduceMotion ? 0.0 : math.sin(phase) * 3.0;
    final haloPaint = Paint()
      ..shader = RadialGradient(
        colors: [
          const Color(0xFFFFF59D).withValues(alpha: 0.72),
          const Color(0xFFFFE082).withValues(alpha: 0.22),
          Colors.transparent,
        ],
      ).createShader(Rect.fromCircle(center: sunCenter, radius: 74 + sunPulse));
    canvas.drawCircle(sunCenter, 74 + sunPulse, haloPaint);

    final sunCorePaint = Paint()
      ..color = const Color(0xFFFFF8C5).withValues(alpha: 0.92);
    canvas.drawCircle(sunCenter, 19, sunCorePaint);

    // 3. Soft drifting clouds
    final cloudShift1 = reduceMotion ? 0.0 : (progress * 38.0) - 19.0;
    final cloudShift2 = reduceMotion ? 0.0 : ((1.0 - progress) * 26.0) - 13.0;
    _drawCloud(canvas, Offset(w * 0.66 + cloudShift1, h * 0.22), 1.0);
    _drawCloud(canvas, Offset(w * 0.18 + cloudShift2, h * 0.18), 0.72);

    // 4. Distant hills
    final farHillPath = Path()
      ..moveTo(0, h * 0.54)
      ..quadraticBezierTo(w * 0.18, h * 0.43, w * 0.36, h * 0.50)
      ..quadraticBezierTo(w * 0.55, h * 0.57, w * 0.74, h * 0.41)
      ..quadraticBezierTo(w * 0.89, h * 0.31, w, h * 0.43)
      ..lineTo(w, h)
      ..lineTo(0, h)
      ..close();
    canvas.drawPath(
      farHillPath,
      Paint()..color = const Color(0xFFA7D3AF).withValues(alpha: 0.62),
    );

    final midHillPath = Path()
      ..moveTo(0, h * 0.58)
      ..quadraticBezierTo(w * 0.25, h * 0.50, w * 0.52, h * 0.57)
      ..quadraticBezierTo(w * 0.78, h * 0.63, w, h * 0.49)
      ..lineTo(w, h)
      ..lineTo(0, h)
      ..close();
    canvas.drawPath(
      midHillPath,
      Paint()..color = const Color(0xFF7EC088).withValues(alpha: 0.70),
    );

    // 5. Small palm silhouettes and countryside hut on the right ridge
    _drawPalmTree(
      canvas,
      Offset(w * 0.09, h * 0.56),
      scale: 0.72,
      sway: reduceMotion ? 0.0 : math.sin(phase) * 0.04,
      color: const Color(0xFF3E7B4A).withValues(alpha: 0.72),
    );
    _drawPalmTree(
      canvas,
      Offset(w * 0.90, h * 0.53),
      scale: 0.92,
      sway: reduceMotion ? 0.0 : math.cos(phase) * 0.04,
      color: const Color(0xFF2E6B3B).withValues(alpha: 0.80),
    );
    _drawFarmHouse(canvas, Offset(w * 0.80, h * 0.555));

    // 6. Layered soft green paddy fields
    final paddyBackPath = Path()
      ..moveTo(0, h * 0.62)
      ..quadraticBezierTo(w * 0.32, h * 0.57, w * 0.66, h * 0.62)
      ..quadraticBezierTo(w * 0.85, h * 0.65, w, h * 0.60)
      ..lineTo(w, h)
      ..lineTo(0, h)
      ..close();
    canvas.drawPath(
      paddyBackPath,
      Paint()
        ..shader = LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [
            const Color(0xFF9CD975).withValues(alpha: 0.88),
            const Color(0xFF6BBF59).withValues(alpha: 0.88),
          ],
        ).createShader(Rect.fromLTWH(0, h * 0.57, w, h * 0.43)),
    );

    // Paddy terrace ridges
    final ridgePaint = Paint()
      ..color = const Color(0xFF4B9444).withValues(alpha: 0.28)
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.4;
    for (var i = 0; i < 4; i++) {
      final yBase = h * (0.65 + i * 0.052);
      final ridge = Path()
        ..moveTo(0, yBase)
        ..quadraticBezierTo(w * 0.45, yBase - 8, w, yBase + 3);
      canvas.drawPath(ridge, ridgePaint);
    }

    // Gentle paddy blades along the terrace band
    final bladePaint = Paint()
      ..color = const Color(0xFF3A8337).withValues(alpha: 0.35)
      ..strokeCap = StrokeCap.round
      ..strokeWidth = 1.5;
    final bladeStep = math.max(18.0, w / 22);
    for (var x = 10.0; x < w; x += bladeStep) {
      final sway = reduceMotion ? 0.0 : math.sin(phase + x * 0.05) * 2.2;
      final baseY = h * 0.72 + ((x * 7) % 14);
      canvas.drawLine(
        Offset(x, baseY),
        Offset(x + sway - 2, baseY - 11),
        bladePaint,
      );
      canvas.drawLine(
        Offset(x + 4, baseY + 1),
        Offset(x + 4 + sway + 2, baseY - 9),
        bladePaint,
      );
    }

    // Smooth bottom fade into scaffold background (#F4FAF4)
    final bottomFadeRect = Rect.fromLTWH(0, h * 0.72, w, h * 0.28);
    canvas.drawRect(
      bottomFadeRect,
      Paint()
        ..shader = LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [
            const Color(0xFFF4FAF4).withValues(alpha: 0.0),
            const Color(0xFFF4FAF4).withValues(alpha: 0.82),
            const Color(0xFFF4FAF4),
          ],
          stops: const [0.0, 0.65, 1.0],
        ).createShader(bottomFadeRect),
    );

    // 7. Gentle floating leaves
    _drawFloatingLeaf(
      canvas,
      w: w,
      h: h,
      baseX: 0.16,
      baseY: 0.31,
      driftX: 16,
      driftY: 8,
      scale: 0.95,
      phaseOffset: 0.2,
      phase: phase,
      color: const Color(0xFF4CAF50).withValues(alpha: 0.75),
    );
    _drawFloatingLeaf(
      canvas,
      w: w,
      h: h,
      baseX: 0.58,
      baseY: 0.14,
      driftX: 20,
      driftY: 6,
      scale: 1.05,
      phaseOffset: 1.8,
      phase: phase,
      color: const Color(0xFF66BB6A).withValues(alpha: 0.78),
    );
    _drawFloatingLeaf(
      canvas,
      w: w,
      h: h,
      baseX: 0.76,
      baseY: 0.33,
      driftX: 14,
      driftY: 9,
      scale: 0.78,
      phaseOffset: 3.4,
      phase: phase,
      color: const Color(0xFF43A047).withValues(alpha: 0.65),
    );
    _drawFloatingLeaf(
      canvas,
      w: w,
      h: h,
      baseX: 0.34,
      baseY: 0.23,
      driftX: 12,
      driftY: 7,
      scale: 0.72,
      phaseOffset: 4.7,
      phase: phase,
      color: const Color(0xFF81C784).withValues(alpha: 0.70),
    );
  }

  void _drawCloud(Canvas canvas, Offset center, double scale) {
    final paint = Paint()..color = Colors.white.withValues(alpha: 0.68);
    canvas.drawCircle(center, 15 * scale, paint);
    canvas.drawCircle(
      center.translate(-14 * scale, 4 * scale),
      11 * scale,
      paint,
    );
    canvas.drawCircle(
      center.translate(15 * scale, 4 * scale),
      12 * scale,
      paint,
    );
    canvas.drawRRect(
      RRect.fromRectAndRadius(
        Rect.fromCenter(
          center: center.translate(0, 7 * scale),
          width: 44 * scale,
          height: 14 * scale,
        ),
        Radius.circular(8 * scale),
      ),
      paint,
    );
  }

  void _drawPalmTree(
    Canvas canvas,
    Offset base, {
    required double scale,
    required double sway,
    required Color color,
  }) {
    canvas.save();
    canvas.translate(base.dx, base.dy);
    canvas.scale(scale);
    canvas.rotate(sway);

    final trunkPaint = Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = 3.0
      ..strokeCap = StrokeCap.round;

    final trunk = Path()
      ..moveTo(0, 0)
      ..quadraticBezierTo(-4, -22, 2, -42);
    canvas.drawPath(trunk, trunkPaint);

    final frondPaint = Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2.0
      ..strokeCap = StrokeCap.round;
    const frondAngles = [-2.5, -1.9, -1.2, -0.5, 0.2, 0.8];
    for (final angle in frondAngles) {
      final dx = math.cos(angle) * 16;
      final dy = math.sin(angle) * 12;
      final frond = Path()
        ..moveTo(2, -42)
        ..quadraticBezierTo(2 + dx * 0.55, -46 + dy * 0.35, 2 + dx, -38 + dy);
      canvas.drawPath(frond, frondPaint);
    }
    canvas.restore();
  }

  void _drawFarmHouse(Canvas canvas, Offset origin) {
    final wallPaint = Paint()..color = const Color(0xFFF6E7C8);
    final roofPaint = Paint()..color = const Color(0xFF9E5A3C);
    final doorPaint = Paint()..color = const Color(0xFF6D4C41);

    final wallRect = Rect.fromLTWH(origin.dx - 15, origin.dy - 12, 30, 14);
    canvas.drawRRect(
      RRect.fromRectAndRadius(wallRect, const Radius.circular(2)),
      wallPaint,
    );

    final roof = Path()
      ..moveTo(origin.dx - 19, origin.dy - 11)
      ..lineTo(origin.dx, origin.dy - 23)
      ..lineTo(origin.dx + 19, origin.dy - 11)
      ..close();
    canvas.drawPath(roof, roofPaint);

    canvas.drawRect(
      Rect.fromLTWH(origin.dx - 3, origin.dy - 7, 6, 9),
      doorPaint,
    );
  }

  void _drawFloatingLeaf(
    Canvas canvas, {
    required double w,
    required double h,
    required double baseX,
    required double baseY,
    required double driftX,
    required double driftY,
    required double scale,
    required double phaseOffset,
    required double phase,
    required Color color,
  }) {
    final dx = reduceMotion ? 0.0 : math.sin(phase + phaseOffset) * driftX;
    final dy = reduceMotion ? 0.0 : math.cos(phase + phaseOffset) * driftY;
    final tilt = reduceMotion
        ? -0.35
        : -0.35 + math.sin(phase * 1.2 + phaseOffset) * 0.28;

    canvas.save();
    canvas.translate(w * baseX + dx, h * baseY + dy);
    canvas.rotate(tilt);
    canvas.scale(scale);

    final leafPath = Path()
      ..moveTo(-9, 0)
      ..quadraticBezierTo(0, -7, 9, 0)
      ..quadraticBezierTo(0, 7, -9, 0)
      ..close();
    canvas.drawPath(leafPath, Paint()..color = color);

    final veinPaint = Paint()
      ..color = Colors.white.withValues(alpha: 0.45)
      ..strokeWidth = 1.0
      ..strokeCap = StrokeCap.round;
    canvas.drawLine(const Offset(-6, 0), const Offset(6, 0), veinPaint);

    canvas.restore();
  }

  @override
  bool shouldRepaint(covariant _AgriculturalScenePainter oldDelegate) {
    return oldDelegate.progress != progress ||
        oldDelegate.reduceMotion != reduceMotion;
  }
}
