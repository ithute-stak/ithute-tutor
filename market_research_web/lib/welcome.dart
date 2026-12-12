import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'shared/widgets/tutor_brand.dart';

enum WelcomeEvent { started, back, next, finish }

typedef WelcomeState = ({bool? seen, int step, bool finishing});

class WelcomeBloc extends Bloc<WelcomeEvent, WelcomeState> {
  WelcomeBloc() : super((seen: null, step: 0, finishing: false)) {
    on<WelcomeEvent>((event, emit) async {
      if (state.finishing || state.seen == true) return;
      if (event == WelcomeEvent.started) {
        bool seen = false;
        try {
          seen =
              (await SharedPreferences.getInstance()).getBool(FirstVisit.preferenceKey) ?? false;
        } catch (_) {}
        if (!emit.isDone) emit((seen: seen, step: 0, finishing: false));
        return;
      }
      if (state.seen == null) return;
      if (event == WelcomeEvent.finish || event == WelcomeEvent.next && state.step == 2) {
        emit((seen: false, step: state.step, finishing: true));
        try {
          await (await SharedPreferences.getInstance()).setBool(FirstVisit.preferenceKey, true);
        } catch (_) {}
        if (!emit.isDone) emit((seen: true, step: state.step, finishing: false));
        return;
      }
      final next = event == WelcomeEvent.back ? state.step - 1 : state.step + 1;
      if (next >= 0 && next <= 2) emit((seen: false, step: next, finishing: false));
    });
  }
}

class FirstVisit extends StatelessWidget {
  const FirstVisit({super.key, required this.child});
  final Widget child;
  static const preferenceKey = 'ithute_welcome_seen_v1';
  static const slides = [
    (
      Icons.auto_awesome_rounded,
      'Your future starts here.',
      'Discover Ithute School',
      'We are building a new way to learn practical technology skills in Lesotho. Your interests will help shape our school.'
    ),
    (
      Icons.terminal_rounded,
      'Find your next skill.',
      'Explore the possibilities',
      'Discover programming, artificial intelligence, digital business and more. Read about each course and choose what interests you.'
    ),
    (
      Icons.location_on_outlined,
      'Help us come closer.',
      'Shape our first campus',
      'Tell us where you live, how you prefer to learn and what fits your budget. The survey is anonymous and no payment is required.'
    ),
  ];
  @override
  Widget build(BuildContext context) => BlocProvider(
      create: (_) => WelcomeBloc()..add(WelcomeEvent.started),
      child: BlocBuilder<WelcomeBloc, WelcomeState>(builder: (context, state) {
        final (:seen, :step, :finishing) = state;
        final bloc = context.read<WelcomeBloc>();
        void finish() => bloc.add(WelcomeEvent.finish);
        if (seen == true) return child;
        if (seen == null) return const Scaffold(body: Center(child: CircularProgressIndicator()));
        final slide = slides[step];
        final motion = MediaQuery.disableAnimationsOf(context)
            ? Duration.zero
            : const Duration(milliseconds: 250);
        return Scaffold(
          backgroundColor: const Color(0xfff4f8f7),
          appBar: AppBar(
            backgroundColor: const Color(0xff102c35),
            foregroundColor: Colors.white,
            flexibleSpace: const DecoratedBox(
                decoration: BoxDecoration(
                    gradient: LinearGradient(colors: [Color(0xff102c35), Color(0xff12665e)]))),
            title: const TutorBrand(),
            actions: [
              TextButton(
                  onPressed: finishing ? null : finish,
                  style: TextButton.styleFrom(foregroundColor: Colors.white),
                  child: const Text('Skip')),
              const SizedBox(width: 8)
            ],
          ),
          body: SafeArea(child: LayoutBuilder(builder: (context, constraints) {
            final wide = constraints.maxWidth >= 850;
            final art = Container(
              height: wide ? 460 : 210,
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(28),
                gradient: const LinearGradient(
                    colors: [Color(0xff102c35), Color(0xff087f75)],
                    begin: Alignment.topLeft,
                    end: Alignment.bottomRight),
              ),
              child: Center(
                  child: AnimatedSwitcher(
                      duration: motion,
                      child: Container(
                        key: ValueKey(step),
                        width: wide ? 180 : 116,
                        height: wide ? 180 : 116,
                        decoration: BoxDecoration(
                            shape: BoxShape.circle,
                            color: Colors.white.withValues(alpha: .12),
                            border: Border.all(color: Colors.white24)),
                        child:
                            Icon(slide.$1, color: const Color(0xffb9f4e1), size: wide ? 94 : 62),
                      ))),
            );
            final copy = Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                mainAxisSize: MainAxisSize.min,
                children: [
                  Row(children: [
                    for (var i = 0; i < slides.length; i++)
                      AnimatedContainer(
                          duration: motion,
                          margin: const EdgeInsets.only(right: 6),
                          width: i == step ? 32 : 9,
                          height: 8,
                          decoration: BoxDecoration(
                              color:
                                  i == step ? const Color(0xff087f75) : const Color(0xffcbdad6),
                              borderRadius: BorderRadius.circular(8))),
                    const Spacer(),
                    Text('${step + 1} / 3'),
                  ]),
                  const SizedBox(height: 24),
                  AnimatedSwitcher(
                      duration: motion,
                      layoutBuilder: (current, previous) => current ?? const SizedBox.shrink(),
                      child: Column(
                          key: ValueKey(step),
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(slide.$3.toUpperCase(),
                                style: const TextStyle(
                                    color: Color(0xff087f75),
                                    fontWeight: FontWeight.w800,
                                    letterSpacing: 1.1,
                                    fontSize: 12)),
                            const SizedBox(height: 10),
                            Text(slide.$2,
                                style: TextStyle(
                                    fontSize: wide ? 44 : 32,
                                    height: 1.12,
                                    fontWeight: FontWeight.w800,
                                    color: const Color(0xff102c35))),
                            const SizedBox(height: 14),
                            Text(slide.$4,
                                style: const TextStyle(
                                    fontSize: 16, height: 1.6, color: Color(0xff53676b))),
                          ])),
                  const SizedBox(height: 30),
                  FilledButton(
                      onPressed: finishing ? null : () => bloc.add(WelcomeEvent.next),
                      child: Text(step == 2 ? 'Start survey' : 'Next')),
                  if (step > 0)
                    TextButton(
                        onPressed: finishing ? null : () => bloc.add(WelcomeEvent.back),
                        child: const Text('Back')),
                ]);
            return SingleChildScrollView(
                padding: EdgeInsets.all(wide ? 40 : 20),
                child: Center(
                    child: ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 1080),
                        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                          if (wide)
                            Row(children: [
                              Expanded(child: art),
                              const SizedBox(width: 48),
                              Expanded(child: copy)
                            ])
                          else ...[art, const SizedBox(height: 24), copy],
                        ]))));
          })),
        );
      }));
}
