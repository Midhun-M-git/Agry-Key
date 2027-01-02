import 'dart:math' as math;
import 'package:flutter/material.dart';
import '../services/guest_plot.dart';

class FieldBanner extends StatelessWidget {
  final bool ml, guest;
  final GuestPlot? plot;
  final String? district;
  final double? area;
  final VoidCallback onPrimary, onMap;
  const FieldBanner(
      {super.key,
      required this.ml,
      required this.guest,
      required this.plot,
      required this.district,
      required this.area,
      required this.onPrimary,
      required this.onMap});

  @override
  Widget build(BuildContext context) {
    String t(String en, String mal) => ml ? mal : en;
    final newPlot = guest && plot == null;
    final a = area;
    final heading = newPlot
        ? t('Start with your land', 'കൃഷിയിടം അളക്കാം')
        : a == null || a <= 0
            ? t('My plot', 'കൃഷിയിടം')
            : a < 1
                ? '${(a * 100).toStringAsFixed(2)} ${t("cents", "സെന്റ്")}'
                : '${a.toStringAsFixed(2)} ${t(a == 1 ? "acre" : "acres", "ഏക്കർ")}';
    return DecoratedBox(
        decoration: BoxDecoration(
            color: const Color(0xff0a3929),
            borderRadius: BorderRadius.circular(24),
            image: const DecorationImage(
                image: AssetImage('assets/images/crop-paddy.webp'),
                fit: BoxFit.cover)),
        child: Container(
            padding: const EdgeInsets.all(18),
            decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(24),
                gradient: const LinearGradient(
                    begin: Alignment.bottomLeft,
                    end: Alignment.topRight,
                    colors: [
                      Color(0xff073628),
                      Color(0xe2093826),
                      Color(0x54012816)
                    ],
                    stops: [
                      0,
                      .49,
                      1
                    ])),
            child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(children: [
                    Expanded(
                        child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                          Row(children: [
                            const Icon(Icons.location_on_outlined,
                                color: Color(0xffe2f6be), size: 18),
                            const SizedBox(width: 4),
                            Expanded(
                                child: Text(
                                    [
                                      t('My plot', 'കൃഷിയിടം'),
                                      if (district?.isNotEmpty == true)
                                        district!
                                    ].join(' · '),
                                    style: const TextStyle(
                                        color: Color(0xffe2f6be),
                                        fontWeight: FontWeight.w700,
                                        fontSize: 14)))
                          ]),
                          const SizedBox(height: 9),
                          Text(heading,
                              style: const TextStyle(
                                  fontSize: 25,
                                  height: 1.24,
                                  fontWeight: FontWeight.w800,
                                  color: Colors.white)),
                          if (newPlot)
                            Padding(
                                padding: const EdgeInsets.only(top: 6),
                                child: Text(
                                    t('Tap the corners or walk the boundary',
                                        'മൂലകൾ തൊടൂ, അല്ലെങ്കിൽ ചുറ്റി നടക്കൂ'),
                                    style: const TextStyle(
                                        color: Colors.white, fontSize: 15)))
                        ])),
                    if (plot != null) ...[
                      const SizedBox(width: 8),
                      Material(
                          color: const Color(0xa0093727),
                          borderRadius: BorderRadius.circular(16),
                          child: InkWell(
                              key: const Key('guest-map'),
                              onTap: onMap,
                              borderRadius: BorderRadius.circular(16),
                              child: Padding(
                                  padding: const EdgeInsets.all(8),
                                  child: Column(children: [
                                    CustomPaint(
                                        size: const Size(66, 49),
                                        painter: _Outline(plot!)),
                                    const SizedBox(height: 6),
                                    Text(t('Edit map', 'മാപ്പ്'),
                                        style: const TextStyle(
                                            fontWeight: FontWeight.w700,
                                            color: Colors.white))
                                  ]))))
                    ]
                  ]),
                  const SizedBox(height: 18),
                  FilledButton(
                      onPressed: onPrimary,
                      key: ValueKey(guest
                          ? (newPlot ? 'guest-map' : 'resume-plot')
                          : 'guest-plan'),
                      style: FilledButton.styleFrom(
                          backgroundColor: const Color(0xffffda69),
                          foregroundColor: const Color(0xff123929),
                          padding: const EdgeInsets.symmetric(
                              horizontal: 14, vertical: 12),
                          minimumSize: const Size(0, 52),
                          shape: RoundedRectangleBorder(
                              borderRadius: BorderRadius.circular(15))),
                      child: Row(children: [
                        Icon(
                            newPlot ? Icons.map_outlined : Icons.grass_rounded),
                        const SizedBox(width: 10),
                        Expanded(
                            child: Text(
                                newPlot
                                    ? t('Mark my plot',
                                        'മാപ്പിൽ അടയാളപ്പെടുത്താം')
                                    : t('What should I grow?', 'എന്ത് നടാം?'),
                                style: const TextStyle(
                                    fontSize: 17,
                                    fontWeight: FontWeight.w800))),
                        const Icon(Icons.arrow_forward_rounded)
                      ]))
                ])));
  }
}

/// Display a scaled outline, never an unregistered overlay on the photograph.
class _Outline extends CustomPainter {
  final GuestPlot plot;
  const _Outline(this.plot);
  @override
  void paint(Canvas canvas, Size size) {
    final ratio = math.cos(plot.center.latitude * math.pi / 180);
    final points = plot.vertices
        .map((v) => Offset((v.longitude - plot.center.longitude) * ratio,
            plot.center.latitude - v.latitude))
        .toList();
    final bounds = (Path()..addPolygon(points, true)).getBounds();
    if (bounds.isEmpty) return;
    final scale = math.min(
        (size.width - 8) / bounds.width, (size.height - 8) / bounds.height);
    final fit = [
      for (final p in points)
        (p - bounds.center) * scale + size.center(Offset.zero)
    ];
    final path = Path()..addPolygon(fit, true);
    canvas.drawPath(path, Paint()..color = const Color(0x667fbe4d));
    canvas.drawPath(
        path,
        Paint()
          ..color = const Color(0xffffd563)
          ..style = PaintingStyle.stroke
          ..strokeWidth = 2
          ..strokeJoin = StrokeJoin.round);
    if (fit.length <= 12) {
      for (final p in fit) {
        canvas.drawCircle(p, 3, Paint()..color = Colors.white);
      }
    }
  }

  @override
  bool shouldRepaint(_Outline oldDelegate) => oldDelegate.plot != plot;
}
