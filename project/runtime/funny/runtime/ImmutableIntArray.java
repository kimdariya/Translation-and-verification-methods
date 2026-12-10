package funny.runtime;

import java.util.Arrays;

public final class ImmutableIntArray {
    private final int[] data;

    private ImmutableIntArray(int[] data) {
        this.data = data;
    }

    public static ImmutableIntArray of() {
        return new ImmutableIntArray(new int[0]);
    }

    public static ImmutableIntArray of(int... elems) {
        if (elems == null) {
            return new ImmutableIntArray(new int[0]);
        }
        return new ImmutableIntArray(Arrays.copyOf(elems, elems.length));
    }

    public static ImmutableIntArray copyOf(int[] src) {
        if (src == null) {
            return new ImmutableIntArray(new int[0]);
        }
        return new ImmutableIntArray(Arrays.copyOf(src, src.length));
    }

    public static ImmutableIntArray copyOf(ImmutableIntArray other) {
        if (other == null) {
            return new ImmutableIntArray(new int[0]);
        }
        return new ImmutableIntArray(Arrays.copyOf(other.data, other.data.length));
    }

    public static ImmutableIntArray allocate(int size) {
        if (size < 0) {
            throw new NegativeArraySizeException("Negative array size: " + size);
        }
        return new ImmutableIntArray(new int[size]);
    }

    public int length() {
        return data.length;
    }

    public int get(int index) {
        if (index < 0 || index >= data.length) {
            throw new ArrayIndexOutOfBoundsException("Index " + index + " out of bounds for length " + data.length);
        }
        return data[index];
    }

    public ImmutableIntArray with(int index, int value) {
        if (index < 0 || index >= data.length) {
            throw new ArrayIndexOutOfBoundsException("Index " + index + " out of bounds for length " + data.length);
        }
        int[] next = Arrays.copyOf(data, data.length);
        next[index] = value;
        return new ImmutableIntArray(next);
    }
}