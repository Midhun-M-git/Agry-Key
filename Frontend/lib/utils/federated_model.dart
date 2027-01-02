import 'dart:math';

const saleCrops = {'banana', 'paddy', 'ginger', 'groundnut', 'tapioca'};
const saleProducts = {...saleCrops, 'leaves', 'stems', 'straw', 'riceFish'};

DateTime saleDay(DateTime now) {
  final d = now.toUtc().add(const Duration(hours: 5, minutes: 30));
  return DateTime.utc(d.year, d.month, d.day);
}

DateTime? _day(Object? value) {
  if (value is! String || value.length != 10) return null;
  final day = DateTime.tryParse('${value}T00:00:00Z');
  return day?.toIso8601String().substring(0, 10) == value ? day : null;
}

// A seasonal logistic model per product. Cyclic features join December to
// January. The target is a randomized gain indicator, never rupees or yield.
List<double> _features(int month) {
  final a = 2 * pi * (month - 1) / 12;
  return [1, sin(a), cos(a)];
}

double _dot(List<double> w, List<double> x) => w[0] + w[1] * x[1] + w[2] * x[2];

List<double>? trainSaleModel(List<double> base, Map records, DateTime day) {
  final examples = <({List<double> x, double y})>[];
  for (final e in records.values) {
    if (e is! Map || e['label'] is! bool) continue;
    final d = _day(e['day']);
    if (d == null || !d.isBefore(day) || day.difference(d).inDays > 365) {
      continue;
    }
    examples.add((x: _features(d.month), y: e['label'] ? 1.0 : 0.0));
  }
  if (examples.isEmpty) return null;
  final w = base.toList();
  for (var epoch = 0; epoch < 3; epoch++) {
    final gradient = [0.0, 0.0, 0.0];
    for (final e in examples) {
      final error = e.y - 1 / (1 + exp(-_dot(w, e.x)));
      for (var j = 0; j < 3; j++) {
        gradient[j] += error * e.x[j];
      }
    }
    for (var j = 0; j < 3; j++) {
      w[j] += 0.2 * (gradient[j] / examples.length - 0.05 * w[j]);
    }
  }
  final delta = List.generate(3, (j) => w[j] - base[j]);
  final norm = sqrt(delta.fold<double>(0, (s, v) => s + v * v));
  return delta.map((v) => v * min(1.0, 0.349999 / max(norm, 1e-10))).toList();
}

class SaleModel {
  final int version;
  final List<double> weights;
  final bool submitted, open;
  final DateTime? published;
  SaleModel._(
      this.version, this.weights, this.submitted, this.open, this.published);
  factory SaleModel.parse(Map data, DateTime day) {
    final v = data['version'],
        w = data['weights'],
        date = _day(data['published']);
    if (v is! int ||
        v < 0 ||
        w is! List ||
        w.length != 3 ||
        !w.every((n) => n is num && n.isFinite && n.abs() <= 2) ||
        data['submitted'] is! bool ||
        data['open'] is! bool ||
        (date == null && (data['published'] != null || w.any((n) => n != 0))) ||
        (date != null &&
            (v == 0 ||
                date.isAfter(day) ||
                day.difference(date).inDays >= 90))) {
      throw const FormatException('Invalid farm model');
    }
    return SaleModel._(v, w.cast<num>().map((n) => n.toDouble()).toList(),
        data['submitted'], data['open'], date);
  }
  // Coarse signal for tie-breaking and buyer checks. A neutral score is
  // deliberately different from missing evidence (null).
  int? signal(DateTime day, {int afterDays = 0}) {
    final date = published;
    if (date == null ||
        day.isBefore(date) ||
        day.difference(date).inDays >= 90) {
      return null;
    }
    final score =
        _dot(weights, _features(day.add(Duration(days: afterDays)).month));
    return score.abs() < 0.1 ? 0 : score.sign.toInt();
  }
}

class SaleRound {
  final String pool;
  final DateTime day;
  final Map<String, SaleModel> models;
  SaleRound._(this.pool, this.day, this.models);
  factory SaleRound.parse(
      Map data, int profile, String state, String district, DateTime now) {
    final pool = data['pool'],
        date = _day(data['day']),
        models = data['models'];
    bool matches(dynamic v, String expected) =>
        v is String && v.trim().toLowerCase() == expected.trim().toLowerCase();
    if (data['protocol'] != 'sales-v1' ||
        data['profile_id'] != profile ||
        !matches(data['state'], state) ||
        !matches(data['district'], district) ||
        pool is! String ||
        !RegExp(r'^[a-f0-9]{64}$').hasMatch(pool) ||
        date == null ||
        date.isAfter(now) ||
        now.difference(date).inDays >= 90 ||
        models is! Map ||
        models.length != saleProducts.length ||
        !saleProducts.every((k) => models[k] is Map)) {
      throw const FormatException('Wrong farm model');
    }
    return SaleRound._(pool, date, {
      for (final product in saleProducts)
        product: SaleModel.parse(models[product], date)
    });
  }
}
