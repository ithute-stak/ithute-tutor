import 'dart:math' as math;
import 'package:flutter/material.dart';
import '../../core/theme/ithute_theme.dart';
import 'panel.dart';

const _palette = [
  Color(0xff087f75),
  Color(0xff5cb9a7),
  Color(0xff4167b0),
  Color(0xffe0a64d),
  Color(0xff7954ae),
  Color(0xffb46c8a),
  Color(0xff41848d),
  Color(0xff769451),
  Color(0xffb56d43),
  Color(0xff78849c),
];

class DistributionCard extends StatelessWidget {
  const DistributionCard({
    super.key,
    required this.title,
    required this.values,
  });
  final String title;
  final Map<String, dynamic> values;

  @override
  Widget build(BuildContext context) {
    final entries =
        values.entries
            .where((e) => e.value is num && (e.value as num) > 0)
            .toList()
          ..sort((a, b) => (b.value as num).compareTo(a.value as num));
    final counts = entries.map((e) => (e.value as num).toDouble()).toList();
    final total = counts.fold<double>(0, (sum, count) => sum + count);
    return IthutePanel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            title,
            style: const TextStyle(
              color: ink,
              fontSize: 18,
              fontWeight: FontWeight.w800,
            ),
          ),
          const SizedBox(height: 4),
          const Text(
            'Share of responses by district',
            style: TextStyle(color: muted, fontSize: 12),
          ),
          const SizedBox(height: 20),
          if (entries.isEmpty)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 20),
              child: Text('No responses yet.', style: TextStyle(color: muted)),
            )
          else
            LayoutBuilder(
              builder: (context, c) {
                final donut = SizedBox(
                  width: 142,
                  height: 142,
                  child: Stack(
                    alignment: Alignment.center,
                    children: [
                      Positioned.fill(
                        child: CustomPaint(
                          painter: _DistributionPainter(counts, total),
                        ),
                      ),
                      Padding(
                        padding: const EdgeInsets.all(24),
                        child: Column(
                          mainAxisAlignment: MainAxisAlignment.center,
                          children: [
                            FittedBox(
                              fit: BoxFit.scaleDown,
                              child: Text(
                                total.toStringAsFixed(0),
                                style: const TextStyle(
                                  color: ink,
                                  fontSize: 26,
                                  fontWeight: FontWeight.w800,
                                ),
                              ),
                            ),
                            const Text(
                              'responses',
                              style: TextStyle(color: muted, fontSize: 11),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                );
                final legend = Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    for (var i = 0; i < entries.length; i++)
                      Padding(
                        padding: const EdgeInsets.symmetric(vertical: 5),
                        child: Row(
                          children: [
                            Container(
                              width: 10,
                              height: 10,
                              decoration: BoxDecoration(
                                color: _palette[i % _palette.length],
                                shape: BoxShape.circle,
                              ),
                            ),
                            const SizedBox(width: 8),
                            Expanded(
                              child: Text(
                                entries[i].key,
                                style: const TextStyle(
                                  color: ink,
                                  fontSize: 13,
                                ),
                              ),
                            ),
                            const SizedBox(width: 6),
                            Text(
                              entries[i].value.toString(),
                              style: const TextStyle(
                                color: ink,
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                          ],
                        ),
                      ),
                  ],
                );
                if (c.maxWidth >= 390) {
                  return Row(
                    crossAxisAlignment: CrossAxisAlignment.center,
                    children: [
                      donut,
                      const SizedBox(width: 20),
                      Expanded(child: legend),
                    ],
                  );
                }
                return Column(
                  children: [donut, const SizedBox(height: 16), legend],
                );
              },
            ),
        ],
      ),
    );
  }
}

class _DistributionPainter extends CustomPainter {
  const _DistributionPainter(this.counts, this.total);
  final List<double> counts;
  final double total;

  @override
  void paint(Canvas canvas, Size size) {
    if (total <= 0) return;
    final rect = (Offset.zero & size).deflate(12);
    final paint = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 20;
    var angle = -math.pi / 2;
    for (var i = 0; i < counts.length; i++) {
      final sweep = 2 * math.pi * counts[i] / total;
      paint.color = _palette[i % _palette.length];
      canvas.drawArc(rect, angle, sweep, false, paint);
      angle += sweep;
    }
  }

  @override
  bool shouldRepaint(covariant _DistributionPainter oldDelegate) =>
      oldDelegate.counts != counts || oldDelegate.total != total;
}
