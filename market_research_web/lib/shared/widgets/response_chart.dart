import 'dart:math' as math;
import 'package:flutter/material.dart';
import '../../core/theme/ithute_theme.dart';
import 'panel.dart';

/// Discrete response counts by period: does not interpolate between dates.
class ResponseChart extends StatelessWidget {
  const ResponseChart({
    super.key,
    required this.values,
    required this.period,
    required this.onPeriodChanged,
  });

  final Map<String, dynamic> values;
  final String period;
  final ValueChanged<String> onPeriodChanged;

  @override
  Widget build(BuildContext context) {
    final sorted = values.entries.where((e) => e.value is num).toList()
      ..sort((a, b) => a.key.compareTo(b.key));
    final recent = sorted.skip(math.max(0, sorted.length - 12)).toList();
    final max = recent.fold<double>(
      1,
      (m, e) => math.max(m, (e.value as num).toDouble()),
    );
    return IthutePanel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Text(
            'Response trends',
            style: TextStyle(
              fontSize: 18,
              fontWeight: FontWeight.w800,
              color: ink,
            ),
          ),
          const SizedBox(height: 4),
          const Text(
            'Latest 12 periods with responses (weeks start Monday).',
            style: TextStyle(color: muted, fontSize: 12),
          ),
          const SizedBox(height: 12),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              for (final p in ['daily', 'weekly', 'monthly'])
                ChoiceChip(
                  label: Text(p[0].toUpperCase() + p.substring(1)),
                  selected: period == p,
                  onSelected: (_) => onPeriodChanged(p),
                ),
            ],
          ),
          const SizedBox(height: 16),
          if (recent.isEmpty)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 24),
              child: Text('No responses yet.', style: TextStyle(color: muted)),
            )
          else
            LayoutBuilder(
              builder: (context, c) {
                final width = math.max(c.maxWidth, recent.length * 78.0);
                return SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: SizedBox(
                    width: width,
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        for (final e in recent)
                          Expanded(
                            child: Semantics(
                              label: '${e.key}: ${e.value} responses',
                              child: Tooltip(
                                message: '${e.key}: ${e.value} responses',
                                child: Padding(
                                  padding: const EdgeInsets.symmetric(
                                    horizontal: 4,
                                  ),
                                  child: Column(
                                    children: [
                                      SizedBox(
                                        height: 144,
                                        child: Column(
                                          mainAxisAlignment:
                                              MainAxisAlignment.end,
                                          children: [
                                            Text(
                                              e.value.toString(),
                                              style: const TextStyle(
                                                fontWeight: FontWeight.w700,
                                                color: ink,
                                              ),
                                            ),
                                            const SizedBox(height: 6),
                                            TweenAnimationBuilder<double>(
                                              duration:
                                                  MediaQuery.disableAnimationsOf(
                                                    context,
                                                  )
                                                  ? Duration.zero
                                                  : const Duration(
                                                      milliseconds: 360,
                                                    ),
                                              tween: Tween(
                                                begin: 0,
                                                end: ((e.value as num) / max)
                                                    .clamp(0.0, 1.0)
                                                    .toDouble(),
                                              ),
                                              builder: (context, fraction, _) =>
                                                  Container(
                                                    height: 112 * fraction,
                                                    width: 30,
                                                    decoration: BoxDecoration(
                                                      gradient:
                                                          const LinearGradient(
                                                            begin: Alignment
                                                                .bottomCenter,
                                                            end: Alignment
                                                                .topCenter,
                                                            colors: [
                                                              Color(0xff087f75),
                                                              Color(0xff68cbb6),
                                                            ],
                                                          ),
                                                      borderRadius:
                                                          BorderRadius.circular(
                                                            6,
                                                          ),
                                                    ),
                                                  ),
                                            ),
                                          ],
                                        ),
                                      ),
                                      const Divider(height: 12),
                                      Text(
                                        e.key,
                                        textAlign: TextAlign.center,
                                        style: const TextStyle(
                                          fontSize: 10,
                                          color: muted,
                                        ),
                                      ),
                                    ],
                                  ),
                                ),
                              ),
                            ),
                          ),
                      ],
                    ),
                  ),
                );
              },
            ),
        ],
      ),
    );
  }
}
