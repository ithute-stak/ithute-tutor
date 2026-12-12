import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import '../../core/theme/ithute_theme.dart';
import '../../research_bloc.dart';
import '../../contact_panel.dart';
import '../../course_detail.dart';

class SurveyPanel extends StatelessWidget {
  const SurveyPanel({super.key, required this.state});
  final ResearchState state;
  Map<String, String> catalog(String key) => {
    for (final item in (state.options[key] as List? ?? []))
      item.toString(): item.toString(),
  };
  Widget dropdown(
    BuildContext context,
    String key,
    String label,
    Map<String, String> options,
  ) => DropdownButtonFormField<String>(
    key: ValueKey(key),
    initialValue: options.containsKey(state.answers[key])
        ? state.answers[key]
        : null,
    isExpanded: true,
    icon: const Icon(Icons.keyboard_arrow_down_rounded, color: teal),
    dropdownColor: Colors.white,
    borderRadius: BorderRadius.circular(14),
    menuMaxHeight: 360,
    decoration: InputDecoration(
      labelText: label,
      prefixIcon: Icon(switch (key) {
        'district' => Icons.map_outlined,
        'campus' => Icons.location_on_outlined,
        'budget' => Icons.account_balance_wallet_outlined,
        'schedule' => Icons.calendar_today_outlined,
        'device' => Icons.devices_outlined,
        'internet' => Icons.wifi,
        'readiness' => Icons.event_available_outlined,
        _ => Icons.list_alt_outlined,
      }, size: 21),
    ),
    items: options.entries
        .map(
          (e) => DropdownMenuItem(
            value: e.key,
            child: Text(e.value, overflow: TextOverflow.ellipsis),
          ),
        )
        .toList(),
    onChanged: state.busy
        ? null
        : (v) {
            if (v != null)
              context.read<ResearchBloc>().add(AnswerChanged(key, v));
          },
  );
  Widget pair(BuildContext context, Widget a, Widget b) => LayoutBuilder(
    builder: (context, c) => c.maxWidth >= 560
        ? Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(child: a),
              const SizedBox(width: 12),
              Expanded(child: b),
            ],
          )
        : Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [a, const SizedBox(height: 12), b],
          ),
  );
  Widget choice(
    BuildContext context,
    String key,
    String label,
    Map<String, String> values,
  ) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(
        label,
        style: const TextStyle(fontWeight: FontWeight.w700, color: ink),
      ),
      const SizedBox(height: 8),
      Wrap(
        spacing: 8,
        runSpacing: 8,
        children: [
          for (final e in values.entries)
            ChoiceChip(
              label: Text(e.value),
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(12),
              ),
              side: BorderSide(
                color: state.answers[key] == e.key
                    ? teal
                    : const Color(0xffcbdad6),
              ),
              selectedColor: const Color(0xffd9f1eb),
              backgroundColor: const Color(0xfff8fbfa),
              labelStyle: TextStyle(
                color: state.answers[key] == e.key ? teal : ink,
                fontWeight: FontWeight.w600,
              ),
              selected: state.answers[key] == e.key,
              onSelected: state.busy
                  ? null
                  : (_) => context.read<ResearchBloc>().add(
                      AnswerChanged(key, e.key),
                    ),
            ),
        ],
      ),
    ],
  );
  @override
  Widget build(BuildContext context) {
    final bloc = context.read<ResearchBloc>();
    final duration = MediaQuery.disableAnimationsOf(context)
        ? Duration.zero
        : const Duration(milliseconds: 260);
    final compact = MediaQuery.sizeOf(context).width < 480;
    return Container(
      padding: EdgeInsets.all(compact ? 18 : 28),
      decoration: BoxDecoration(
        color: Colors.white,
        border: Border.all(color: const Color(0xffdce7e4)),
        borderRadius: BorderRadius.circular(24),
        boxShadow: const [
          BoxShadow(
            color: Color(0x0d102c35),
            blurRadius: 30,
            offset: Offset(0, 10),
          ),
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (state.status == ResearchStatus.success) ...[
            const Icon(Icons.check_circle_rounded, color: teal, size: 64),
            const SizedBox(height: 18),
            const Text(
              'Thank you for shaping Ithute!',
              textAlign: TextAlign.center,
              style: TextStyle(
                fontSize: 26,
                fontWeight: FontWeight.w800,
                color: ink,
              ),
            ),
            const SizedBox(height: 12),
            const Text(
              'Your response has been received. This is an expression of interest, not an admission or payment request.',
              textAlign: TextAlign.center,
            ),
            const SizedBox(height: 12),
            SelectableText(state.reference ?? '', textAlign: TextAlign.center),
            if (state.reference != null)
              ContactPanel(reference: state.reference!),
            const SizedBox(height: 20),
            OutlinedButton(
              onPressed: () => bloc.add(const SurveyReset()),
              child: const Text('Back to survey'),
            ),
          ] else if (state.options.isEmpty) ...[
            const Text(
              'Register your interest',
              style: TextStyle(
                fontSize: 27,
                fontWeight: FontWeight.w800,
                color: ink,
              ),
            ),
            const SizedBox(height: 20),
            if (state.error != null) ...[
              Text(state.error!),
              const SizedBox(height: 12),
              FilledButton(
                onPressed: () => bloc.add(const SurveyStarted()),
                child: const Text('Try again'),
              ),
            ] else
              const LinearProgressIndicator(),
          ] else ...[
            Text(
              'STEP ${state.step + 1} OF 3',
              style: const TextStyle(
                color: teal,
                fontWeight: FontWeight.w800,
                fontSize: 12,
                letterSpacing: 1.2,
              ),
            ),
            const SizedBox(height: 8),
            const Text(
              'Register your interest',
              style: TextStyle(
                fontSize: 27,
                fontWeight: FontWeight.w800,
                color: ink,
              ),
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                for (var i = 0; i < 3; i++)
                  Expanded(
                    child: Padding(
                      padding: EdgeInsets.only(right: i == 2 ? 0 : 6),
                      child: AnimatedContainer(
                        duration: duration,
                        height: 5,
                        decoration: BoxDecoration(
                          color: i <= state.step
                              ? teal
                              : const Color(0xffe2ebe9),
                          borderRadius: BorderRadius.circular(5),
                        ),
                      ),
                    ),
                  ),
              ],
            ),
            const SizedBox(height: 22),
            AnimatedSize(
              duration: duration,
              alignment: Alignment.topCenter,
              child: AnimatedSwitcher(
                duration: duration,
                layoutBuilder: (current, previous) =>
                    current ?? const SizedBox.shrink(),
                child: Column(
                  key: ValueKey(state.step),
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text(
                      [
                        'Where would you learn?',
                        'What excites you?',
                        'Make learning work for you.',
                      ][state.step],
                      style: const TextStyle(
                        fontSize: 21,
                        fontWeight: FontWeight.w800,
                        color: ink,
                      ),
                    ),
                    const SizedBox(height: 8),
                    Text(
                      [
                        'Tell us about your area and preferred campus.',
                        'Explore each course, then accept the skills you want to learn.',
                        'Tell us about your access, budget and availability.',
                      ][state.step],
                      style: const TextStyle(color: muted, height: 1.4),
                    ),
                    const SizedBox(height: 20),
                    if (state.step == 0) ...[
                      pair(
                        context,
                        dropdown(
                          context,
                          'district',
                          'District',
                          catalog('districts'),
                        ),
                        TextFormField(
                          initialValue: state.answers['town'],
                          maxLength: 100,
                          enabled: !state.busy,
                          decoration: const InputDecoration(
                            labelText: 'Town or village',
                            prefixIcon: Icon(Icons.place_outlined, size: 21),
                            hintText: 'Enter your town or village',
                            counterText: '',
                          ),
                          onChanged: (v) => bloc.add(AnswerChanged('town', v)),
                        ),
                      ),
                      const SizedBox(height: 18),
                      choice(context, 'mode', 'How would you like to learn?', {
                        'online': 'Online',
                        'physical': 'In person',
                        'hybrid': 'Both',
                      }),
                      const SizedBox(height: 18),
                      if (state.answers['mode'] != 'online')
                        dropdown(
                          context,
                          'campus',
                          'Preferred campus',
                          catalog('campuses')..remove('Not applicable'),
                        ),
                    ] else if (state.step == 1) ...[
                      LayoutBuilder(
                        builder: (context, c) => Wrap(
                          spacing: 10,
                          runSpacing: 10,
                          children: [
                            for (final course in catalog('courses').keys)
                              SizedBox(
                                width: c.maxWidth >= 460
                                    ? (c.maxWidth - 10) / 2
                                    : c.maxWidth,
                                child: Card(
                                  elevation: 0,
                                  color: state.courses.contains(course)
                                      ? const Color(0xffe4f5ef)
                                      : const Color(0xfff8fbfa),
                                  shape: RoundedRectangleBorder(
                                    borderRadius: BorderRadius.circular(14),
                                    side: BorderSide(
                                      color: state.courses.contains(course)
                                          ? teal
                                          : const Color(0xffdce7e4),
                                    ),
                                  ),
                                  margin: EdgeInsets.zero,
                                  child: ListTile(
                                    leading: Icon(
                                      state.courses.contains(course)
                                          ? Icons.check_circle
                                          : Icons.school_outlined,
                                      color: teal,
                                    ),
                                    title: Text(
                                      ((state.options['course_details']
                                                      as Map?)?[course]
                                                  as Map?)?['label']
                                              ?.toString() ??
                                          course,
                                    ),
                                    subtitle: Text(
                                      state.courses.contains(course)
                                          ? 'Selected'
                                          : 'View course details',
                                    ),
                                    trailing: const Icon(Icons.chevron_right),
                                    onTap: state.busy
                                        ? null
                                        : () async {
                                            final accepted = await Navigator.of(context).push<bool>(
                                              MaterialPageRoute(
                                                builder: (_) => CourseDetailPage(
                                                  course:
                                                      ((state.options['course_details']
                                                                  as Map?)?[course]
                                                              as Map?)?['label']
                                                          ?.toString() ??
                                                      course,
                                                  content:
                                                      ((state.options['course_details']
                                                                  as Map?)?[course]
                                                              as Map?)?['content']
                                                          ?.toString() ??
                                                      '',
                                                  topics:
                                                      (((state.options['course_details']
                                                                      as Map?)?[course]
                                                                  as Map?)?['topics']
                                                              as List?)
                                                          ?.cast<String>(),
                                                  selected: state.courses
                                                      .contains(course),
                                                ),
                                              ),
                                            );
                                            if (!context.mounted ||
                                                accepted == null ||
                                                bloc.isClosed)
                                              return;
                                            if (accepted !=
                                                bloc.state.courses.contains(
                                                  course,
                                                )) {
                                              bloc.add(CourseToggled(course));
                                            }
                                          },
                                  ),
                                ),
                              ),
                          ],
                        ),
                      ),
                      const SizedBox(height: 12),
                      Text(
                        '${state.courses.length} selected',
                        style: const TextStyle(
                          color: teal,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                    ] else ...[
                      pair(
                        context,
                        dropdown(context, 'budget', 'Monthly tuition', {
                          'under200': 'Below M200',
                          '200-399': 'M200–399',
                          '400-599': 'M400–599',
                          '600-999': 'M600–999',
                          '1000+': 'M1,000 or more',
                          'unsure': 'Not sure',
                        }),
                        dropdown(context, 'schedule', 'Preferred schedule', {
                          'weekday': 'Weekdays',
                          'evening': 'Evenings',
                          'weekend': 'Weekends',
                          'flexible': 'Flexible',
                        }),
                      ),
                      const SizedBox(height: 12),
                      pair(
                        context,
                        dropdown(context, 'device', 'Device access', {
                          'computer': 'Computer',
                          'phone': 'Phone only',
                          'none': 'None',
                        }),
                        dropdown(context, 'internet', 'Internet access', {
                          'reliable': 'Reliable',
                          'limited': 'Limited',
                          'none': 'None',
                        }),
                      ),
                      const SizedBox(height: 12),
                      dropdown(context, 'readiness', 'When would you enrol?', {
                        'ready': 'When classes open',
                        'later': 'Later',
                        'exploring': 'Just exploring',
                      }),
                      const SizedBox(height: 12),
                      CheckboxListTile(
                        contentPadding: EdgeInsets.zero,
                        title: const Text(
                          'I agree to Ithute using my anonymous answers for school planning. This is not an admission application.',
                        ),
                        value: state.consent,
                        onChanged: state.busy
                            ? null
                            : (v) => bloc.add(ConsentChanged(v ?? false)),
                      ),
                    ],
                  ],
                ),
              ),
            ),
            if (state.error != null) ...[
              const SizedBox(height: 16),
              Semantics(
                liveRegion: true,
                child: Text(
                  state.error!,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
              ),
            ],
            const SizedBox(height: 24),
            Row(
              children: [
                if (state.step > 0) ...[
                  OutlinedButton(
                    onPressed: state.busy
                        ? null
                        : () => bloc.add(StepChanged(state.step - 1)),
                    child: const Text('Back'),
                  ),
                  const SizedBox(width: 10),
                ],
                Expanded(
                  child: FilledButton(
                    onPressed: state.busy
                        ? null
                        : () => bloc.add(
                            state.step == 2
                                ? const SurveySubmitted()
                                : StepChanged(state.step + 1),
                          ),
                    style: FilledButton.styleFrom(
                      padding: const EdgeInsets.symmetric(vertical: 18),
                    ),
                    child: state.busy
                        ? const SizedBox(
                            width: 20,
                            height: 20,
                            child: CircularProgressIndicator(
                              strokeWidth: 2,
                              color: Colors.white,
                            ),
                          )
                        : Text(
                            state.step == 2 ? 'Submit interest' : 'Continue',
                          ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 14),
            const Row(
              children: [
                Icon(Icons.verified_user_outlined, size: 17, color: muted),
                SizedBox(width: 8),
                Expanded(
                  child: Text(
                    'Anonymous survey. No payment required.',
                    style: TextStyle(color: muted, fontSize: 12),
                  ),
                ),
              ],
            ),
          ],
        ],
      ),
    );
  }
}
