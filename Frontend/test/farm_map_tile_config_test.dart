import 'package:agrikey/core/map_tile_config.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('satellite layer caps maxNativeZoom at 18 to avoid Esri rural zoom-19 placeholders', () {
    expect(MapTileConfig.maxNativeZoomFor(FarmMapLayerType.satellite), 18);
  });

  test('standard OSM layer allows native zoom 19', () {
    expect(MapTileConfig.maxNativeZoomFor(FarmMapLayerType.standard), 19);
  });
}
