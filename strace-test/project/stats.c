/* Reads integers from stdin and prints "<count> <sum> <max>". */
#include <stdio.h>

int main(void) {
    long value, sum = 0, max = 0;
    int count = 0;
    while (scanf("%ld", &value) == 1) {
        if (value > max) max = value;
        sum += value;
        count++;
    }
    printf("%d %ld %ld\n", count, sum, max);
    return 0;
}
