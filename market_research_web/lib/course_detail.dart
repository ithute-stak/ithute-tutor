import 'package:flutter/material.dart';
import 'course_content.dart';

const courseTopics = <String, List<String>>{
  'Computer literacy': ['Using computers, files and folders', 'Word processing and spreadsheets', 'Email, internet research and online safety'],
  'Programming': ['Variables, conditions and loops', 'Functions, problem solving and debugging', 'Build small programs and practical projects'],
  'Web development': ['HTML and CSS for responsive websites', 'JavaScript and interactive pages', 'Web APIs and publishing a website'],
  'Mobile development': ['Mobile interface design', 'App navigation, forms and data', 'Build and test a mobile application'],
  'Cybersecurity': ['Passwords, authentication and safe browsing', 'Network security and threat awareness', 'Defensive security in authorized practice labs'],
  'AI': ['How artificial intelligence works', 'Using AI tools responsibly and effectively', 'Data, basic machine learning and practical AI projects'],
  'Graphic design': ['Colour, typography and layout', 'Digital illustration and image editing', 'Design posters, branding and social media graphics'],
  'Networking': ['IP addresses, routers and switches', 'Wi-Fi and local network setup', 'Network troubleshooting and security basics'],
  'Hardware repair': ['Computer components and safe handling', 'Diagnosing common hardware problems', 'Maintenance, upgrades and troubleshooting'],
  'Digital business': ['Online business models and digital marketing', 'E-commerce and customer management', 'Digital payments and basic business planning'],
  'Other': ['Explore additional technology learning interests', 'Help Ithute identify future course offerings'],
};

class CourseDetailPage extends StatelessWidget {
  const CourseDetailPage({super.key, required this.course, required this.selected, this.topics, this.content = ''});
  final String course;
  final bool selected;
  final List<String>? topics;
  final String content;
  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Course details')),
    bottomNavigationBar: SafeArea(top: false, child: Padding(
      padding: const EdgeInsets.fromLTRB(20, 8, 20, 12),
      child: Center(heightFactor: 1, child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 760),
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          FilledButton.icon(onPressed: () => Navigator.pop(context, true), icon: const Icon(Icons.check), label: const Text('Accept course')),
          const SizedBox(height: 8),
          OutlinedButton.icon(onPressed: () => Navigator.pop(context, false), icon: const Icon(Icons.close), label: const Text('Reject course')),
        ]),
      )),
    )),
    body: SafeArea(child: Center(child: ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 760),
      child: ListView(padding: const EdgeInsets.all(20), children: [
        Text(course, style: Theme.of(context).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.bold)),
        const SizedBox(height: 12),
        const Text('Explore the proposed learning topics before choosing this course.'),
        if (content.isNotEmpty) CourseContent(source: content),
        const SizedBox(height: 24),
        Text('What you could learn', style: Theme.of(context).textTheme.titleLarge),
        const SizedBox(height: 12),
        for (final topic in topics ?? courseTopics[course] ?? ['Course content will be developed based on student interest.'])
          ListTile(contentPadding: EdgeInsets.zero, leading: const Icon(Icons.check_circle_outline), title: Text(topic)),
        const SizedBox(height: 16),
        const Text('These are proposed topics for market research. Final curriculum, fees and duration are not yet confirmed.'),
        const SizedBox(height: 24),
        if (selected) const Padding(padding: EdgeInsets.only(top: 12), child: Text('This course is currently selected. Rejecting it will remove it from your selections.')),
      ]),
    ))),
  );
}
