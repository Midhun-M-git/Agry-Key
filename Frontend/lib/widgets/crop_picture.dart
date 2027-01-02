import 'package:flutter/material.dart';

/// Small local illustrations so the crop picker works with no download or
/// dependency on the device's emoji font. The parent provides the spoken name.
class CropPicture extends CustomPainter {
  final String crop;
  const CropPicture(this.crop);

  @override
  bool shouldRepaint(CropPicture oldDelegate) => crop != oldDelegate.crop;

  @override
  void paint(Canvas canvas, Size size) {
    canvas.scale(size.width / 64, size.height / 64);
    const leaf = Color(0xff377a40);
    const brown = Color(0xff7e4724);
    const ochre = Color(0xffd49132);
    const gold = Color(0xffffce45);
    const cream = Color(0xfffff4d9);
    void oval(double x, double y, double rx, double ry, Color color,
        [double angle = 0]) {
      canvas.save();
      canvas.translate(x, y);
      canvas.rotate(angle);
      canvas.drawOval(
          Rect.fromCenter(center: Offset.zero, width: rx * 2, height: ry * 2),
          Paint()..color = color);
      canvas.restore();
    }

    void stroke(Path path, Color color, double width) {
      canvas.drawPath(
          path,
          Paint()
            ..style = PaintingStyle.stroke
            ..strokeCap = StrokeCap.round
            ..strokeJoin = StrokeJoin.round
            ..strokeWidth = width
            ..color = color);
    }

    switch (crop) {
      case 'banana':
        stroke(
            Path()
              ..moveTo(17, 8)
              ..lineTo(20, 19),
            leaf,
            7);
        for (var i = 0; i < 3; i++) {
          final end = 55.0 - i * 7;
          final path = Path()
            ..moveTo(20, 18)
            ..quadraticBezierTo(22.0 - i * 7, 51.0 + i * 7, end, 28.0 + i * 11);
          stroke(path, brown, 14);
          stroke(path, i == 2 ? gold : const Color(0xffffaf18), 11);
          oval(end, 28.0 + i * 11, 2, 3, brown, -0.4);
        }
      case 'paddy':
        stroke(
            Path()
              ..moveTo(20, 57)
              ..quadraticBezierTo(20, 0, 49, 14),
            leaf,
            3);
        oval(14, 42, 4, 17, leaf, -.44);
        oval(32, 43, 4, 20, leaf, .78);
        for (var i = 0; i < 6; i++) {
          final x = 32.0 + i * 4;
          final y = 14 + (i - 2) * (i - 2) * 1.0;
          oval(x, y - 4, 3, 6, ochre, -.8 + i * .18);
          oval(x, y + 5, 3, 6, const Color(0xffedb22b), .75 - i * .14);
        }
      case 'ginger':
        final root = Path()
          ..moveTo(13, 47)
          ..lineTo(45, 20)
          ..lineTo(53, 24)
          ..moveTo(25, 37)
          ..lineTo(22, 22)
          ..lineTo(15, 21)
          ..moveTo(37, 29)
          ..lineTo(41, 46)
          ..lineTo(48, 43);
        stroke(root, brown, 17);
        stroke(root, const Color(0xffdc9e56), 14);
        oval(13, 47, 6, 7, gold, -.7);
        oval(24, 29, 7, 1, brown, -.14);
        oval(40, 39, 7, 1, brown, -.24);
        oval(32, 32, 7, 1, brown, .86);
      case 'groundnut':
        for (var i = 0; i < 2; i++) {
          canvas.save();
          canvas.translate(23.0 + i * 20, 25.0 + i * 13);
          canvas.rotate(.67);
          for (final y in [-8.0, 8.0]) {
            oval(0, y, 10, 13, brown);
            oval(0, y, 9, 12, const Color(0xffe9b45f));
            for (final x in [-4.0, 0.0, 4.0]) {
              oval(x, y, 1, 6, ochre);
            }
          }
          canvas.restore();
        }
      case 'tapioca':
        oval(23, 26, 10, 26, brown, .68);
        oval(39, 34, 12, 28, const Color(0xff9b5935), .68);
        oval(23, 53, 12, 7, brown, .58);
        oval(23, 53, 10, 5, cream, .58);
        for (var i = 0; i < 4; i++) {
          oval(35.0 + i * 4, 43.0 - i * 6, 6, 1, brown, .56);
        }
      case 'coconut':
        oval(25, 26, 20, 21, brown);
        for (final p in const [
          Offset(15, 20),
          Offset(24, 17),
          Offset(22, 26)
        ]) {
          oval(p.dx, p.dy, 2.7, 2.7, const Color(0xff442710));
        }
        oval(40, 42, 21, 16, brown, -.56);
        oval(39, 39, 19, 13, cream, -.56);
        oval(39, 39, 12, 8, const Color(0xffc6d9ce), -.56);
    }
  }
}
