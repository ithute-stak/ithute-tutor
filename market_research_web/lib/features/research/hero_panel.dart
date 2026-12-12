import 'package:flutter/material.dart';

class HeroPanel extends StatelessWidget {
  const HeroPanel({super.key});
  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, c) {
      final compact = c.maxWidth < 500;
      return Container(
        clipBehavior: Clip.antiAlias,
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(28),
          gradient: const LinearGradient(
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
            colors: [Color(0xff102c35), Color(0xff12665e)],
          ),
        ),
        child: Stack(
          children: [
            Positioned(
              top: -78,
              right: -75,
              child: Container(
                width: 230,
                height: 230,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  border: Border.all(color: Colors.white12, width: 35),
                ),
              ),
            ),
            Positioned(
              bottom: -70,
              left: -40,
              child: Container(
                width: 180,
                height: 180,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  border: Border.all(color: Colors.white12, width: 25),
                ),
              ),
            ),
            Padding(
              padding: EdgeInsets.all(compact ? 24 : 36),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 12,
                      vertical: 8,
                    ),
                    decoration: BoxDecoration(
                      color: Colors.white12,
                      borderRadius: BorderRadius.circular(30),
                    ),
                    child: const Text(
                      '✦  LEARN. BUILD. GROW.',
                      style: TextStyle(
                        color: Color(0xffa9f2dc),
                        fontSize: 12,
                        fontWeight: FontWeight.w700,
                        letterSpacing: 1,
                      ),
                    ),
                  ),
                  const SizedBox(height: 22),
                  Text(
                    'Shape your future with Ithute.',
                    style: TextStyle(
                      color: Colors.white,
                      fontSize: compact ? 34 : 48,
                      height: 1.08,
                      fontWeight: FontWeight.w800,
                      letterSpacing: -1.4,
                    ),
                  ),
                  const SizedBox(height: 18),
                  const Text(
                    'A new way to learn technology in Lesotho. Help us decide where our first physical campus should open and what we should teach.',
                    style: TextStyle(
                      color: Color(0xffdbefeb),
                      height: 1.5,
                      fontSize: 16,
                    ),
                  ),
                  const SizedBox(height: 24),
                  const Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      HeroTag(Icons.public, '10 districts'),
                      HeroTag(Icons.laptop_mac, 'Online + campus'),
                      HeroTag(Icons.schedule, '3 minute survey'),
                    ],
                  ),
                  if (!compact) ...[
                    const SizedBox(height: 28),
                    const Divider(color: Colors.white24),
                    const SizedBox(height: 12),
                    const Text(
                      'Your voice shapes the next generation of technology education.',
                      style: TextStyle(color: Colors.white70, height: 1.5),
                    ),
                  ],
                ],
              ),
            ),
          ],
        ),
      );
    },
  );
}

class HeroTag extends StatelessWidget {
  const HeroTag(this.icon, this.label, {super.key});
  final IconData icon;
  final String label;
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
    decoration: BoxDecoration(
      border: Border.all(color: Colors.white24),
      borderRadius: BorderRadius.circular(12),
    ),
    child: Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Icon(icon, color: Colors.white70, size: 16),
        const SizedBox(width: 6),
        Text(label, style: const TextStyle(color: Colors.white, fontSize: 12)),
      ],
    ),
  );
}
